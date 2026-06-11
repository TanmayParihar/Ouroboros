"""
host_app.py — PC-side UART client for the Ouroboros Vision Mamba accelerator.

Sends images to the Zynq-7020 over a serial port and displays predictions.

Usage
-----
  # Single image file:
  python host_app.py --port COM3 --image path/to/img.png

  # MNIST test-set sample (downloads dataset if needed):
  python host_app.py --port COM3 --mnist 0          # first test image
  python host_app.py --port COM3 --mnist 42 --verify # compare against CPU model

  # CIFAR-10 test-set sample:
  python host_app.py --port COM3 --cifar10 0

  # Run all 10 class examples from MNIST (demo loop):
  python host_app.py --port COM3 --mnist-demo

  # List available serial ports:
  python host_app.py --list-ports

  # Custom baud rate (default 921600):
  python host_app.py --port /dev/ttyUSB0 --baud 115200 --image img.png

Protocol
--------
  Host → Zynq:  "IMG:<w>:<h>:<fmt>\\r\\n"  then  w*h*channels raw bytes
  Zynq → Host:  "RESULT:<class_id>:<conf_pct>:<ssm_cycles>:<time_us>\\r\\n"

  fmt codes: 0 = GRAY (1 channel), 1 = RGB (3 channels)

  The Zynq also emits human-readable xil_printf output on the same UART —
  those lines are printed as "[DBG] ..." and do not affect protocol parsing.
"""

import argparse
import os
import sys
import time

import serial
import serial.tools.list_ports

from PIL import Image
import numpy as np

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
DEFAULT_BAUD    = 921600
TIMEOUT_READY   = 30.0    # seconds to wait for "READY" after power-on
TIMEOUT_RESULT  = 10.0    # seconds to wait for RESULT line after sending image
IMG_FORMAT_GRAY = 0
IMG_FORMAT_RGB  = 1

CIFAR10_LABELS = [
    "airplane", "automobile", "bird", "cat", "deer",
    "dog", "frog", "horse", "ship", "truck",
]
MNIST_LABELS = [str(i) for i in range(10)]


# ---------------------------------------------------------------------------
# Serial helpers
# ---------------------------------------------------------------------------

class OuroborosClient:
    """Manages UART communication with the Zynq bare-metal application."""

    def __init__(self, port: str, baud: int = DEFAULT_BAUD, verbose: bool = False):
        self.verbose = verbose
        print(f"[HOST] Opening {port} @ {baud} baud …")
        self.ser = serial.Serial(
            port     = port,
            baudrate = baud,
            bytesize = serial.EIGHTBITS,
            parity   = serial.PARITY_NONE,
            stopbits = serial.STOPBITS_ONE,
            timeout  = 1.0,   # 1-second read timeout for line polling
        )

    def close(self):
        if self.ser.is_open:
            self.ser.close()

    # ---- low-level -------------------------------------------------------

    def _readline(self, timeout: float) -> str:
        """Read one '\n'-terminated line within timeout, return stripped str."""
        deadline = time.monotonic() + timeout
        buf = b""
        while time.monotonic() < deadline:
            chunk = self.ser.read_until(b"\n")
            if chunk:
                buf += chunk
                if b"\n" in buf:
                    line = buf.split(b"\n")[0].decode("ascii", errors="replace").strip()
                    return line
        raise TimeoutError(f"No line received within {timeout:.1f} s")

    def _send(self, data: bytes) -> None:
        self.ser.write(data)
        self.ser.flush()

    # ---- protocol --------------------------------------------------------

    def wait_ready(self) -> None:
        """
        Block until the board sends "READY" (after boot / SD load).
        Any other lines are printed as debug.
        """
        print(f"[HOST] Waiting for READY (timeout={TIMEOUT_READY:.0f}s) …")
        deadline = time.monotonic() + TIMEOUT_READY
        while time.monotonic() < deadline:
            try:
                line = self._readline(timeout=2.0)
            except TimeoutError:
                continue
            if self.verbose or not line.startswith("RESULT"):
                print(f"[DBG ] {line}")
            if line == "READY":
                print("[HOST] Board is ready.")
                return
        raise TimeoutError(
            "Board did not send READY within timeout. "
            "Check SD card, boot jumpers, and UART wiring."
        )

    def send_image(self, pixels: np.ndarray, width: int, height: int,
                   fmt: int = IMG_FORMAT_GRAY, quiet: bool = False) -> dict:
        """
        Send one image and return the parsed result dict.

        Parameters
        ----------
        pixels : uint8 numpy array, shape (height * width * channels,)  flat C-order
        width, height : image dimensions (must match model's expected size, e.g. 28×28)
        fmt : IMG_FORMAT_GRAY or IMG_FORMAT_RGB

        Returns
        -------
        {class_id, conf_pct, ssm_cycles, time_us}
        """
        assert pixels.dtype == np.uint8, "pixels must be uint8"
        channels = 1 if fmt == IMG_FORMAT_GRAY else 3
        expected = width * height * channels
        assert len(pixels) == expected, \
            f"Expected {expected} bytes, got {len(pixels)}"

        # Flush any stale RX bytes (e.g. leftovers from a previous PuTTY
        # session or a prior ERROR: line) so they can't corrupt our header.
        self.ser.reset_input_buffer()

        # Send header
        header = f"IMG:{width}:{height}:{fmt}\n".encode("ascii")
        if self.verbose:
            print(f"[HOST] Sending header: {header.strip().decode()}")
        self._send(header)

        # Send raw pixel bytes
        self._send(bytes(pixels))
        if self.verbose:
            print(f"[HOST] Sent {len(pixels)} pixel bytes.")

        # Drain debug lines until we get RESULT:...
        deadline = time.monotonic() + TIMEOUT_RESULT
        while time.monotonic() < deadline:
            try:
                line = self._readline(timeout=2.0)
            except TimeoutError:
                continue
            if not quiet and (self.verbose or not line.startswith("RESULT")):
                print(f"[DBG ] {line}")
            if line.startswith("RESULT:"):
                return self._parse_result(line)
            if line.startswith("ERROR:"):
                raise RuntimeError(f"Board returned error: {line}")

        raise TimeoutError(f"No RESULT received within {TIMEOUT_RESULT:.1f} s")

    @staticmethod
    def _parse_result(line: str) -> dict:
        """Parse 'RESULT:<class_id>:<conf_pct>:<ssm_cycles>:<time_us>'"""
        try:
            parts = line.split(":")
            return {
                "class_id"   : int(parts[1]),
                "conf_pct"   : int(parts[2]),
                "ssm_cycles" : int(parts[3]),
                "time_us"    : int(parts[4]),
            }
        except (IndexError, ValueError) as exc:
            raise ValueError(f"Cannot parse result line: {line!r}") from exc


# ---------------------------------------------------------------------------
# Image preparation
# ---------------------------------------------------------------------------

def load_and_resize(path: str, size: int = 28, grayscale: bool = True) -> np.ndarray:
    """
    Load any image file, resize to size×size, convert to uint8 numpy array.

    Returns
    -------
    (size*size,)  uint8  for grayscale
    (size*size*3,) uint8  for RGB (grayscale=False)
    """
    img = Image.open(path)
    if grayscale:
        img = img.convert("L")
    else:
        img = img.convert("RGB")
    img = img.resize((size, size), Image.LANCZOS)
    return np.array(img, dtype=np.uint8).flatten()


def mnist_sample(index: int):
    """
    Load one sample from the MNIST test set (downloads torchvision dataset).
    Returns (pixels_uint8, true_label_int).
    """
    try:
        import torchvision
        import torchvision.transforms as T
    except ImportError:
        sys.exit("[ERROR] torchvision is required for --mnist. "
                 "Install with: pip install torchvision")

    ds = torchvision.datasets.MNIST(
        root="./data", train=False, download=True,
        transform=T.ToTensor())
    img_tensor, label = ds[index]
    # img_tensor: (1, 28, 28)  float [0,1]
    pixels = (img_tensor.squeeze(0).numpy() * 255).clip(0, 255).astype(np.uint8)
    return pixels.flatten(), int(label)


def cifar10_sample(index: int):
    """
    Load one sample from the CIFAR-10 test set; resize+grayscale to 28×28.
    Returns (pixels_uint8, true_label_int).
    """
    try:
        import torchvision
        import torchvision.transforms as T
    except ImportError:
        sys.exit("[ERROR] torchvision is required for --cifar10. "
                 "Install with: pip install torchvision")
    from PIL import Image as PILImage

    ds = torchvision.datasets.CIFAR10(
        root="./data", train=False, download=True,
        transform=T.ToTensor())
    img_tensor, label = ds[index]
    # img_tensor: (3, 32, 32)  float [0,1]
    arr = (img_tensor.permute(1, 2, 0).numpy() * 255).clip(0, 255).astype(np.uint8)
    pil = PILImage.fromarray(arr).convert("L").resize((28, 28), PILImage.LANCZOS)
    return np.array(pil, dtype=np.uint8).flatten(), int(label)


# ---------------------------------------------------------------------------
# CPU reference inference (optional --verify)
# ---------------------------------------------------------------------------

def cpu_predict(pixels_uint8: np.ndarray, ckpt_path: str) -> int:
    """
    Run the float VisionMamba model on the CPU for comparison.
    Returns predicted class index.
    """
    try:
        import torch
        from model import VisionMamba
    except ImportError:
        print("[WARN] torch not available for CPU verification.")
        return -1

    ckpt = torch.load(ckpt_path, map_location="cpu")
    cfg  = ckpt["model_config"]
    model = VisionMamba(
        image_size  = cfg["image_size"],
        patch_size  = cfg["patch_size"],
        channels    = cfg["channels"],
        d_model     = cfg["d_model"],
        d_inner     = cfg["d_inner"],
        n_layers    = cfg["n_layers"],
        num_classes = cfg["num_classes"],
        conv_kernel = cfg["conv_kernel"],
    )
    model.load_state_dict(ckpt["model_state"])
    model.eval()

    # Normalise exactly as in training. Prefer the mean/std recorded in
    # the checkpoint so this path stays aligned with whatever config.bin
    # shipped to the board; fall back to dataset-name defaults for older
    # checkpoints that don't carry these fields.
    img = torch.from_numpy(pixels_uint8.reshape(28, 28).astype(np.float32) / 255.0)
    img = img.unsqueeze(0).unsqueeze(0)   # (1, 1, 28, 28)
    _DS_NORM = {
        "mnist":   ((0.1307,), (0.3081,)),
        "cifar10": ((0.4734,), (0.2516,)),
    }
    mean = cfg.get("norm_mean")
    std  = cfg.get("norm_std")
    if mean is None or std is None:
        mean, std = _DS_NORM[cfg.get("dataset", "mnist")]
    img = (img - float(mean[0])) / float(std[0])

    with torch.no_grad():
        logits = model(img)
    return int(logits.argmax(dim=1).item())


# ---------------------------------------------------------------------------
# Display helpers
# ---------------------------------------------------------------------------

def display_result(result: dict, true_label: int = -1,
                   label_table: list = None) -> None:
    class_id = result["class_id"]
    label    = (label_table[class_id]
                if label_table and class_id < len(label_table)
                else str(class_id))
    true_str = ""
    if true_label >= 0 and label_table:
        true_str = f"  (true: {label_table[true_label]})"
    correct  = "✓" if true_label == class_id else "✗" if true_label >= 0 else ""

    print()
    print("┌─────────────────────────────────────────┐")
    print(f"│  Prediction  : {label:<18s}  {correct:1s}  │")
    if true_str:
        print(f"│  True label  : {label_table[true_label]:<24s}  │")
    print(f"│  Confidence  : {result['conf_pct']:>3d}%                        │")
    print(f"│  SSM cycles  : {result['ssm_cycles']:>12,}                │")
    print(f"│  Total time  : {result['time_us']:>8,} µs  "
          f"({result['time_us']/1000:.1f} ms)      │")
    print("└─────────────────────────────────────────┘")
    print()


# ---------------------------------------------------------------------------
# List ports
# ---------------------------------------------------------------------------

def list_ports() -> None:
    ports = list(serial.tools.list_ports.comports())
    if not ports:
        print("No serial ports found.")
        return
    print(f"{'Port':<15s}  {'Description':<40s}  HWID")
    print("-" * 80)
    for p in sorted(ports):
        print(f"{p.device:<15s}  {p.description:<40s}  {p.hwid}")


# ---------------------------------------------------------------------------
# MNIST demo — send one example of each digit class
# ---------------------------------------------------------------------------

def mnist_demo(client: OuroborosClient, ckpt_path: str = None) -> None:
    print("[DEMO] Sending one example of each MNIST digit…")
    correct = 0
    total   = 10

    # Find first occurrence of each digit in the test set
    try:
        import torchvision
        ds = torchvision.datasets.MNIST(
            root="./data", train=False, download=True)
    except ImportError:
        sys.exit("[ERROR] torchvision required for --mnist-demo")

    seen  = set()
    cases = {}   # digit → (pixel_array, index)
    for idx in range(len(ds)):
        _img, lbl = ds[idx]
        if lbl not in seen:
            seen.add(lbl)
            import torchvision.transforms as T
            img_tensor, _ = torchvision.datasets.MNIST(
                root="./data", train=False, download=False,
                transform=T.ToTensor())[idx]
            pixels = (img_tensor.squeeze(0).numpy() * 255).clip(0, 255).astype(np.uint8).flatten()
            cases[lbl] = (pixels, idx)
        if len(seen) == 10:
            break

    cpu_correct = 0
    for digit in range(10):
        pixels, idx = cases[digit]
        print(f"\n  [DEMO] Digit {digit}  (test index {idx})")

        # CPU reference (optional — only if checkpoint path given)
        cpu_class = -1
        if ckpt_path:
            cpu_class = cpu_predict(pixels, ckpt_path)

        result = client.send_image(pixels, width=28, height=28, fmt=IMG_FORMAT_GRAY)
        fpga_class = result["class_id"]

        display_result(result, true_label=digit, label_table=MNIST_LABELS)

        # Side-by-side CPU / FPGA comparison
        if ckpt_path:
            cpu_ok  = "✓" if cpu_class  == digit else "✗"
            fpga_ok = "✓" if fpga_class == digit else "✗"
            match   = "MATCH" if cpu_class == fpga_class else "DIFFER"
            print(f"  [VERIFY] CPU={cpu_class} {cpu_ok}  FPGA={fpga_class} {fpga_ok}  → {match}")
            if cpu_class == digit:
                cpu_correct += 1

        if fpga_class == digit:
            correct += 1

    print(f"\n[DEMO] FPGA accuracy : {correct}/{total}")
    if ckpt_path:
        print(f"[DEMO] CPU  accuracy : {cpu_correct}/{total}")
        print(f"[DEMO] (CPU reflects float model quality; gap = firmware/quantization loss)")


# ---------------------------------------------------------------------------
# Benchmark mode
# ---------------------------------------------------------------------------

def bench_mode(client: OuroborosClient, pixels: np.ndarray, fmt: int,
               n: int) -> None:
    """
    Send the same image @n times and report latency statistics.

    Three views of latency:
      board total  : the firmware's own end-to-end measurement (time_us)
      ssm (PL)     : pure fabric cycles converted at 100 MHz
      host wall    : PC-side round trip (adds UART transfer + OS overhead)
    """
    print(f"[BENCH] Running {n} inferences on the same image …")

    host_ms, board_ms, ssm_cyc = [], [], []
    pred = None

    for i in range(n):
        t0 = time.perf_counter()
        # quiet=True after the first run so debug/PERF lines print only once
        result = client.send_image(pixels, width=28, height=28, fmt=fmt,
                                   quiet=(i > 0))
        t1 = time.perf_counter()

        host_ms.append((t1 - t0) * 1000.0)
        board_ms.append(result["time_us"] / 1000.0)
        ssm_cyc.append(result["ssm_cycles"])

        if pred is None:
            pred = result["class_id"]
        elif result["class_id"] != pred:
            print(f"[BENCH] WARNING: run {i} predicted {result['class_id']} "
                  f"!= first run {pred} (non-deterministic?!)")
        print(f"[BENCH] run {i+1:3d}/{n}  host={host_ms[-1]:8.2f} ms  "
              f"board={board_ms[-1]:8.2f} ms  ssm_cyc={ssm_cyc[-1]}")

    def stats(v):
        s = sorted(v)
        return (min(v), sum(v) / len(v), s[len(s) // 2],
                s[min(len(s) - 1, int(len(s) * 0.95))], max(v))

    h = stats(host_ms)
    b = stats(board_ms)
    ssm_pl_ms = (sum(ssm_cyc) / len(ssm_cyc)) / 100e6 * 1000.0  # 100 MHz

    print()
    print(f"[BENCH] ===== {n} runs, prediction = {pred} =====")
    print(f"[BENCH]              min      avg      p50      p95      max  (ms)")
    print(f"[BENCH] host wall {h[0]:8.2f} {h[1]:8.2f} {h[2]:8.2f} {h[3]:8.2f} {h[4]:8.2f}")
    print(f"[BENCH] board     {b[0]:8.2f} {b[1]:8.2f} {b[2]:8.2f} {b[3]:8.2f} {b[4]:8.2f}")
    print(f"[BENCH] ssm (PL)  {ssm_pl_ms:8.3f}  (avg {sum(ssm_cyc)/len(ssm_cyc):.0f} cycles @100MHz)")
    print(f"[BENCH] uart+host overhead : {h[1] - b[1]:8.2f} ms  (host avg - board avg)")
    print(f"[BENCH] throughput (host)  : {1000.0 / h[1]:8.2f} img/s")
    print(f"[BENCH] throughput (board) : {1000.0 / b[1]:8.2f} img/s")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Ouroboros PC-side host application",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--port",       help="Serial port (e.g. COM3, /dev/ttyUSB0)")
    parser.add_argument("--baud",       type=int, default=DEFAULT_BAUD,
                        help=f"Baud rate (default {DEFAULT_BAUD})")
    parser.add_argument("--image",      help="Path to an image file to classify")
    parser.add_argument("--mnist",      type=int, metavar="INDEX",
                        help="Classify MNIST test[INDEX]")
    parser.add_argument("--cifar10",    type=int, metavar="INDEX",
                        help="Classify CIFAR-10 test[INDEX]")
    parser.add_argument("--mnist-demo", action="store_true",
                        help="Send one example of each MNIST digit")
    parser.add_argument("--grayscale",  action="store_true", default=True,
                        help="Convert image to grayscale before sending (default on)")
    parser.add_argument("--no-wait",    action="store_true",
                        help="Skip waiting for READY (board already running)")
    parser.add_argument("--bench",      type=int, metavar="N",
                        help="Send the selected image N times and report "
                             "latency stats (combine with --image/--mnist; "
                             "defaults to MNIST test[0] if none given)")
    parser.add_argument("--verify",     help="Path to .pt checkpoint for CPU comparison")
    parser.add_argument("--verbose",    action="store_true",
                        help="Print all UART traffic")
    parser.add_argument("--list-ports", action="store_true",
                        help="List available serial ports and exit")
    args = parser.parse_args()

    # ---- List ports ----
    if args.list_ports:
        list_ports()
        return

    # ---- Validate: port required for all other operations ----
    if not args.port:
        parser.error("--port is required (or use --list-ports)")

    # ---- Open connection ----
    client = OuroborosClient(args.port, baud=args.baud, verbose=args.verbose)

    try:
        if not args.no_wait:
            client.wait_ready()

        # ------------------------------------------------------------------
        # MNIST demo mode
        # ------------------------------------------------------------------
        if args.mnist_demo:
            mnist_demo(client, ckpt_path=args.verify)
            return

        # ------------------------------------------------------------------
        # Single image mode
        # ------------------------------------------------------------------
        pixels    = None
        true_label = -1
        label_table = MNIST_LABELS  # default

        if args.image:
            grayscale = args.grayscale
            pixels = load_and_resize(args.image, size=28, grayscale=grayscale)
            fmt = IMG_FORMAT_GRAY if grayscale else IMG_FORMAT_RGB
            print(f"[HOST] Loaded image: {args.image}  ({28}×{28} "
                  f"{'gray' if grayscale else 'RGB'})")

        elif args.mnist is not None:
            pixels, true_label = mnist_sample(args.mnist)
            fmt = IMG_FORMAT_GRAY
            label_table = MNIST_LABELS
            print(f"[HOST] MNIST test[{args.mnist}]  true label: "
                  f"{MNIST_LABELS[true_label]}")

        elif args.cifar10 is not None:
            pixels, true_label = cifar10_sample(args.cifar10)
            fmt = IMG_FORMAT_GRAY
            label_table = CIFAR10_LABELS
            print(f"[HOST] CIFAR-10 test[{args.cifar10}]  true label: "
                  f"{CIFAR10_LABELS[true_label]}")

        elif args.bench:
            # Benchmark with no image specified: default to MNIST test[0]
            pixels, true_label = mnist_sample(0)
            fmt = IMG_FORMAT_GRAY
            print(f"[HOST] Benchmark default image: MNIST test[0]  "
                  f"true label: {MNIST_LABELS[true_label]}")

        else:
            parser.error("Provide one of: --image, --mnist INDEX, "
                         "--cifar10 INDEX, --mnist-demo, --bench N")

        # ------------------------------------------------------------------
        # Benchmark mode
        # ------------------------------------------------------------------
        if args.bench:
            bench_mode(client, pixels, fmt, args.bench)
            return

        # ---- Optional CPU reference ----
        cpu_class = -1
        if args.verify and (args.mnist is not None or args.cifar10 is not None):
            cpu_class = cpu_predict(pixels, args.verify)
            print(f"[HOST] CPU reference prediction: "
                  f"{label_table[cpu_class] if 0 <= cpu_class < len(label_table) else cpu_class}")

        # ---- Send to board ----
        result = client.send_image(pixels, width=28, height=28, fmt=fmt)
        display_result(result, true_label=true_label, label_table=label_table)

        if cpu_class >= 0:
            match = "MATCH" if result["class_id"] == cpu_class else "MISMATCH"
            print(f"[VERIFY] CPU={label_table[cpu_class]}  "
                  f"FPGA={label_table[result['class_id']]}  → {match}")

    finally:
        client.close()


if __name__ == "__main__":
    main()
