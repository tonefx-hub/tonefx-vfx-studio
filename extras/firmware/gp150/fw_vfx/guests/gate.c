/* Gate (NR block): closes when the playing falls under the threshold.
 *   knobs[0] Thresh 0..100 (0 = -80 dB .. 100 = -20 dB)   knobs[1] Decay 0..100 (release 20 .. 700 ms)   knobs[2] Depth 0..100 (0 = no effect, 100 = fully closed)
 */
#include "vfx1_module.h"

static float env, gain;

void Init(const float *knobs, const uint32_t *beat_ms)
{
    (void)knobs; (void)beat_ms;
    env = 0.0f;
    gain = 1.0f;
}

void Process(float *io, uint16_t nframes, const float *knobs, float *aux,
             const uint8_t *enabled, const uint32_t *beat_ms, void *extra)
{
    (void)aux; (void)beat_ms; (void)extra;
    float thr = gp_db_to_gain(-80.0f + knobs[0] * 0.6f);
    float rel = gp_smooth_coef(20.0f + knobs[1] * 6.8f);
    float att = gp_smooth_coef(2.0f);
    float rdec = gp_smooth_coef(60.0f);
    float floor_ = 1.0f - knobs[2] * 0.01f;
    for (uint16_t i = 0; i < nframes; i++) {
        float a = gp_absf(io[2 * i]), b = gp_absf(io[2 * i + 1]);
        a = a > b ? a : b;
        env += (a > env ? att : rdec) * (a - env);
        float target = env > thr ? 1.0f : floor_;
        gain += (target > gain ? att : rel) * (target - gain);
        if (*enabled) {
            io[2 * i] *= gain;
            io[2 * i + 1] *= gain;
        }
    }
}
