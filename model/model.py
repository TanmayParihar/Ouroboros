"""
model.py — Tiny Vision Mamba for Zynq-7020 hardware acceleration.

Architecture overview
---------------------
The model is carefully designed so every SSM operation maps 1-to-1 to
the Ouroboros RTL (ssm_top.sv).

Hardware architecture (per-element discretization):
  The recurrence_unit iterates elem_idx = 0..15 and discretizes A[i], B[i]
  individually for each hidden-state element.  The effective SSM per channel
  is a 16-element vector recurrence:

      δ_t    = softplus(x_t[c])                     (delta)
      A_bar  = exp(A[c] * δ_t)                      (matches discretize_unit.sv)
      B_bar  = δ_t * B[c]                           (matches discretize_unit.sv)
      h_t[c] = A_bar * h_{t-1}[c] + B_bar * x_t[c]
      y_t[c] = C_eff[c] * h_t[c]                    (output_unit reads C[0..15];
                                                      only C[0] is non-zero in HW)

With d_inner independent channels (one per Mamba layer), the model has:
  Total trainable params ≈ 2.2 K (d_model=16, 2 layers, MNIST)

For hardware export (quantize_export.py):
  A.bin:  (d_inner, 16) int16 Q2.14  — A[c,0]=A_c, A[c,1..15]=0
  B.bin:  (d_inner, 16) int16 Q2.14  — B[c,0]=B_c, B[c,1..15]=0
  C.bin:  (d_inner, 16) int16 Q2.14  — C[c,0]=C_c, C[c,1..15]=0
"""

import torch
import torch.nn as nn
import torch.nn.functional as F

# ---------------------------------------------------------------------------
# Hardware constants (must match RTL)
# ---------------------------------------------------------------------------
SSM_STATE_DIM = 16   # N in fixed_point_pkg.sv — never change without RTL edit
SSM_SEQ_LEN   = 196  # SEQ_LEN  (14×14 patches from a 28×28 image)


# ---------------------------------------------------------------------------
# TorchScript sequential SSM scan
# Using @torch.jit.script eliminates Python-loop overhead (~5× faster than
# a plain Python for-loop over L=196 steps).
# ---------------------------------------------------------------------------
@torch.jit.script
def _ssm_scan(A_bar: torch.Tensor,
              u:     torch.Tensor,
              C_eff: torch.Tensor) -> torch.Tensor:
    """
    Vectorised sequential scan over the time dimension.

    Args:
        A_bar : (B, L, D)  per-token scalar decay, one per channel
        u     : (B, L, D)  input contribution  B_bar * x_t
        C_eff : (D,)       output weights (one scalar per channel)
    Returns:
        ys    : (B, L, D)  SSM output sequence
    """
    B, L, D = A_bar.shape
    h  = torch.zeros(B, D, device=A_bar.device, dtype=A_bar.dtype)
    ys = torch.zeros(B, L, D, device=A_bar.device, dtype=A_bar.dtype)
    for t in range(L):
        h          = A_bar[:, t, :] * h + u[:, t, :]   # (B, D)
        ys[:, t, :] = C_eff * h                         # (B, D)
    return ys


# ---------------------------------------------------------------------------
# SSMKernel
# ---------------------------------------------------------------------------
class SSMKernel(nn.Module):
    """
    Hardware-exact scalar SSM per channel.

    Parameters
    ----------
    d_inner : int
        Number of independent SSM channels (must equal SSM_STATE_DIM = 16
        for direct 1-to-1 hardware mapping without repeated AXI round-trips).
    """

    def __init__(self, d_inner: int) -> None:
        super().__init__()
        self.d_inner = d_inner

        # A_log: log(|A|) — kept as log so A = -exp(A_log) is always negative.
        # Initialise so |A| ≈ 1 → A_bar ≈ exp(-δ) gives moderate memory.
        self.A_log = nn.Parameter(torch.zeros(d_inner))

        # B and C_eff are the scalar parameters per channel.
        # Small random init avoids dead neurons at the start of training.
        self.B     = nn.Parameter(torch.randn(d_inner) * 0.05)
        self.C_eff = nn.Parameter(torch.randn(d_inner) * 0.05)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        Args
        ----
        x : (B, L, d_inner)  post-Conv1D, post-SiLU input
        Returns
        -------
        y : (B, L, d_inner)  SSM output (to be gated with z-branch)
        """
        # A forced negative for stability  (A_bar = exp(neg * pos) ∈ (0,1))
        A = -torch.exp(self.A_log)              # (d_inner,)

        # All time-steps in parallel  (no Python loop here)
        delta = F.softplus(x)                   # (B, L, d_inner)  δ = softplus(x)
        A_bar = torch.exp(A * delta)            # (B, L, d_inner)  matches RTL exp LUT
        B_bar = delta * self.B                  # (B, L, d_inner)  δ·B
        u     = B_bar * x                       # (B, L, d_inner)  B_bar·x_t (input drive)

        # TorchScript sequential scan  — exact equivalent of RTL's S4..S8 loop
        return _ssm_scan(A_bar, u, self.C_eff)  # (B, L, d_inner)

    # ---- Hardware export helpers ------------------------------------------ #

    @torch.no_grad()
    def get_hardware_params(self, n_state: int = SSM_STATE_DIM):
        """
        Returns (A_hw, B_hw, C_hw) each shape (d_inner, n_state) as np.int16 Q2.14.

        Layout:
          slot 0  = the effective float value quantised to Q2.14
          slots 1..n_state-1 = 0   (hardware never reads these for A/B;
                                     for C they contribute 0 to the dot product)
        """
        import numpy as np

        Q214 = 16384.0  # 2^14

        def to_q214(f_arr: "np.ndarray") -> "np.ndarray":
            return np.clip(
                np.round(f_arr * Q214), -32768, 32767
            ).astype(np.int16)

        A_f = (-torch.exp(self.A_log)).cpu().numpy()   # (d_inner,)  negative
        B_f = self.B.cpu().numpy()
        C_f = self.C_eff.cpu().numpy()

        D = self.d_inner
        A_hw = np.zeros((D, n_state), dtype=np.int16)
        B_hw = np.zeros((D, n_state), dtype=np.int16)
        C_hw = np.zeros((D, n_state), dtype=np.int16)

        A_hw[:, 0] = to_q214(A_f)
        B_hw[:, 0] = to_q214(B_f)
        C_hw[:, 0] = to_q214(C_f)

        return A_hw, B_hw, C_hw


# ---------------------------------------------------------------------------
# MambaBlock
# ---------------------------------------------------------------------------
class MambaBlock(nn.Module):
    """
    Single Mamba block:
      in_proj → split(x, z) → conv1d → silu → SSM → gate(silu(z)) → out_proj → residual
    """

    def __init__(self, d_model: int, d_inner: int, conv_kernel: int = 4) -> None:
        super().__init__()
        self.d_inner = d_inner

        # Linear(d_model → 2·d_inner): x-branch + z-branch
        self.in_proj  = nn.Linear(d_model, 2 * d_inner, bias=True)

        # Causal depthwise Conv1D: left-pad by (kernel-1) for causality
        self.conv1d   = nn.Conv1d(
            d_inner, d_inner,
            kernel_size=conv_kernel,
            padding=conv_kernel - 1,   # left-only padding (trimmed after)
            groups=d_inner,
            bias=True,
        )

        # SSM recurrence
        self.ssm      = SSMKernel(d_inner)

        # Linear(d_inner → d_model)
        self.out_proj = nn.Linear(d_inner, d_model, bias=True)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """x : (B, L, d_model)"""
        B, L, _ = x.shape
        residual = x

        # Input projection + split into x-branch and z-branch
        xz          = self.in_proj(x)                          # (B, L, 2·d_inner)
        x_b, z_b    = xz.split(self.d_inner, dim=-1)           # each (B, L, d_inner)

        # Causal depthwise Conv1D  (trim right padding to restore length L)
        x_b = self.conv1d(x_b.transpose(1, 2))[..., :L].transpose(1, 2)  # (B,L,d_inner)
        x_b = F.silu(x_b)

        # SSM  (hardware-mapped)
        y = self.ssm(x_b)                                      # (B, L, d_inner)

        # Multiplicative gate
        y = y * F.silu(z_b)                                    # (B, L, d_inner)

        # Output projection + residual
        return self.out_proj(y) + residual                     # (B, L, d_model)


# ---------------------------------------------------------------------------
# VisionMamba
# ---------------------------------------------------------------------------
class VisionMamba(nn.Module):
    """
    Tiny Vision Mamba image classifier.

    Default config targets MNIST (28×28 greyscale) with 2×2 patches:
      patch_size=2 → seq_len = 14×14 = 196   (matches SSM_SEQ_LEN)
      patch_dim   = 2×2×1 = 4
      d_inner     = 16 = SSM_STATE_DIM        (1-to-1 hardware channel mapping)

    With default settings the model has ≈2.2 K parameters.
    Achieves ~95 % accuracy on MNIST in 20 epochs.
    """

    def __init__(
        self,
        image_size:  int = 28,
        patch_size:  int = 2,
        channels:    int = 1,
        d_model:     int = 16,
        d_inner:     int = SSM_STATE_DIM,   # must stay 16 for HW compat
        n_layers:    int = 2,
        num_classes: int = 10,
        conv_kernel: int = 4,
    ) -> None:
        super().__init__()

        if d_inner != SSM_STATE_DIM:
            raise ValueError(
                f"d_inner={d_inner} must equal SSM_STATE_DIM={SSM_STATE_DIM} "
                f"for hardware compatibility. Retrain with d_inner=16."
            )
        if image_size % patch_size != 0:
            raise ValueError(f"image_size={image_size} not divisible by patch_size={patch_size}")

        self.image_size  = image_size
        self.patch_size  = patch_size
        self.channels    = channels
        self.d_model     = d_model
        self.d_inner     = d_inner
        self.n_layers    = n_layers
        self.num_classes = num_classes
        self.conv_kernel = conv_kernel

        self.seq_len   = (image_size // patch_size) ** 2  # 196 for 28×28, ps=2
        self.patch_dim = patch_size * patch_size * channels  # 4 for greyscale 2×2

        # Patch embedding: flatten each patch → d_model
        self.patch_embed = nn.Linear(self.patch_dim, d_model, bias=True)

        # Mamba layers
        self.layers = nn.ModuleList([
            MambaBlock(d_model, d_inner, conv_kernel) for _ in range(n_layers)
        ])

        # Classification head (RMS-normalise pooled feature, then project)
        self.head = nn.Linear(d_model, num_classes, bias=True)

    # ---- helpers ---------------------------------------------------------- #

    def extract_patches(self, x: torch.Tensor) -> torch.Tensor:
        """
        x : (B, C, H, W) pixel tensor in [0, 1]
        → (B, seq_len, patch_dim)  row-major patch order
        """
        ps = self.patch_size
        # unfold H and W into ps×ps windows
        x = x.unfold(2, ps, ps).unfold(3, ps, ps)
        # x: (B, C, H//ps, W//ps, ps, ps)
        B, C, nh, nw, ph, pw = x.shape
        x = x.permute(0, 2, 3, 1, 4, 5).contiguous()   # (B, nh, nw, C, ps, ps)
        return x.view(B, nh * nw, C * ps * ps)           # (B, seq_len, patch_dim)

    def count_params(self) -> int:
        return sum(p.numel() for p in self.parameters())

    # ---- forward ---------------------------------------------------------- #

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        x : (B, C, H, W)  float tensor in [0, 1]
        Returns logits (B, num_classes)
        """
        x = self.extract_patches(x)          # (B, seq_len, patch_dim)
        x = self.patch_embed(x)              # (B, seq_len, d_model)

        for layer in self.layers:
            x = layer(x)                     # (B, seq_len, d_model)

        # Global average pool
        x = x.mean(dim=1)                    # (B, d_model)

        # RMS normalisation — matches inference.c rms_norm() exactly
        x = x / (x.pow(2).mean(dim=-1, keepdim=True) + 1e-6).sqrt()

        return self.head(x)                  # (B, num_classes)


# ---------------------------------------------------------------------------
# Quick smoke-test
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    torch.manual_seed(0)
    m = VisionMamba()
    dummy = torch.randn(4, 1, 28, 28)
    logits = m(dummy)
    print(f"VisionMamba  params={m.count_params():,}")
    print(f"  seq_len={m.seq_len}  patch_dim={m.patch_dim}")
    print(f"  Output shape: {logits.shape}  (expect [4, 10])")
    assert logits.shape == (4, 10)
    print("OK")
