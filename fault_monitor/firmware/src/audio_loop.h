// audio_loop.h - the MIC:1 streaming mode: microphone FIFO -> log-mel frames -> sliding window -> SSM accelerator
#ifndef AUDIO_LOOP_H
#define AUDIO_LOOP_H
#include "sd_loader.h"      // model_t / model_config_t via inference.h
#include "inference.h"

#define AU_T            192      // frames per decision window (faultmon/spec.py: T)
#define AU_DECIDE_EVERY 8        // a decision every 8 frames (0.27 s)
#define AU_WARM_FRAMES  (AU_T / 2)

/** 1 if the model in `m` is a fault-monitor model (1-D, 192 tokens of 16 mel bands, <= 16 classes). */
int audio_model_ok(const model_t *m);

/** Run the stream until the host sends MIC:0.  Sends F: (frames), D: (decisions), P: (perf) and M: (health) lines.
 *  Returns 0 on a normal stop, a negative number if the microphone block is missing. */
int audio_stream(const model_t *m, u32 ssm_base);
#endif
