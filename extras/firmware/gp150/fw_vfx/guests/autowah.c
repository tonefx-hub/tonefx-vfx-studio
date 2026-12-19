/* Auto Wah (WAH block): a band-pass state-variable filter swept by an LFO or set by hand.
 *   knobs[0] Freq 0..100  centre of the sweep (log, 350 Hz .. 2.3 kHz)
 *   knobs[1] Rate 0..100  0 = manual (Freq only), else the LFO 0.2 .. 5 Hz
 *   knobs[2] Q    0..100  peak
 *   knobs[3] Mix  0..100  dry/wet
 */
#include "vfx1_module.h"

static float lo[2], bp[2], ph;

void Init(const float *knobs, const uint32_t *beat_ms)
{
    (void)knobs; (void)beat_ms;
    lo[0] = lo[1] = bp[0] = bp[1] = 0.0f;
    ph = 0.0f;
}

void Process(float *io, uint16_t nframes, const float *knobs, float *aux,
             const uint8_t *enabled, const uint32_t *beat_ms, void *extra)
{
    (void)aux; (void)beat_ms; (void)extra;
    float rate = knobs[1] * 0.01f;
    float inc = (0.2f + 4.8f * rate) / VFX1_RATE;
    float damp = 1.0f / (1.0f + knobs[2] * 0.08f);         /* 1 .. 0.11 */
    float mix = knobs[3] * 0.01f;
    float centre = knobs[0] * 0.01f;
    for (uint16_t i = 0; i < nframes; i++) {
        float pos = centre;
        if (rate > 0.001f) {
            pos = gp_clampf(centre + 0.45f * gp_sin01(ph), 0.0f, 1.0f);
            ph += inc;
            if (ph >= 1.0f) ph -= 1.0f;
        }
        float f = 0.0459f * gp_exp2f(pos * 2.7f);           /* 2 pi fc / fs: 350 Hz .. 2.3 kHz */
        for (int c = 0; c < 2; c++) {
            float x = io[2 * i + c];
            lo[c] += f * bp[c];
            float hi = x - lo[c] - damp * bp[c];
            bp[c] += f * hi;
            if (*enabled)
                io[2 * i + c] = x * (1.0f - mix) + bp[c] * 2.0f * mix;
        }
    }
}
