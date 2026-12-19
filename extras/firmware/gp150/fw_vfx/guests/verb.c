/* Verb (RVB block): a small Schroeder reverb (4 damped combs + 2 all-passes per side, the right side a bit longer).
 *   knobs[0] Mix 0..100   knobs[1] Decay 0..100   knobs[2] Damp 0..100 (high-frequency loss in the tail)
 */
#include "vfx1_module.h"

#define NC 4
static const uint16_t CL[NC] = {1557, 1617, 1491, 1422};
static const uint16_t AL[2] = {556, 441};
#define SPREAD 23
#define CTOT (1557 + 1617 + 1491 + 1422 + 4 * SPREAD)
#define ATOT (556 + 441 + 2 * SPREAD)

static float cbuf[2][CTOT] VFX1_SRAM;
static float abuf[2][ATOT] VFX1_SRAM;
static uint16_t cpos[2][NC], apos[2][2];
static float cdamp[2][NC];

void Init(const float *knobs, const uint32_t *beat_ms)
{
    (void)knobs; (void)beat_ms;
    for (int s = 0; s < 2; s++) {
        for (int i = 0; i < CTOT; i++) cbuf[s][i] = 0.0f;
        for (int i = 0; i < ATOT; i++) abuf[s][i] = 0.0f;
        for (int k = 0; k < NC; k++) { cpos[s][k] = 0; cdamp[s][k] = 0.0f; }
        apos[s][0] = apos[s][1] = 0;
    }
}

void Process(float *io, uint16_t nframes, const float *knobs, float *aux,
             const uint8_t *enabled, const uint32_t *beat_ms, void *extra)
{
    (void)aux; (void)beat_ms; (void)extra;
    float mix = knobs[0] * 0.01f;
    float fb = 0.70f + knobs[1] * 0.0028f;
    float damp = 0.05f + knobs[2] * 0.0085f;
    for (uint16_t i = 0; i < nframes; i++) {
        float in = (io[2 * i] + io[2 * i + 1]) * 0.15f;
        float out[2];
        for (int s = 0; s < 2; s++) {
            float acc = 0.0f;
            int off = 0;
            for (int k = 0; k < NC; k++) {
                int len = CL[k] + s * SPREAD;
                float *b = cbuf[s] + off;
                float y = b[cpos[s][k]];
                cdamp[s][k] = y * (1.0f - damp) + cdamp[s][k] * damp;
                b[cpos[s][k]] = in + cdamp[s][k] * fb;
                if (++cpos[s][k] >= len) cpos[s][k] = 0;
                acc += y;
                off += len;
            }
            off = 0;
            for (int k = 0; k < 2; k++) {
                int len = AL[k] + s * SPREAD;
                float *b = abuf[s] + off;
                float d = b[apos[s][k]];
                b[apos[s][k]] = acc + 0.5f * d;
                acc = d - acc * 0.5f;
                if (++apos[s][k] >= len) apos[s][k] = 0;
                off += len;
            }
            out[s] = acc;
        }
        if (*enabled) {
            io[2 * i] = io[2 * i] * (1.0f - mix * 0.5f) + out[0] * mix * 2.5f;
            io[2 * i + 1] = io[2 * i + 1] * (1.0f - mix * 0.5f) + out[1] * mix * 2.5f;
        }
    }
}
