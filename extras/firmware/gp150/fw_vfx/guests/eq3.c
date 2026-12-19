/* EQ 3 (EQ block): low (< 250 Hz), mid, high (> 2.5 kHz), each +-12 dB (50 = flat). Two one-pole filters split the signal, so the bands add back to the input.
 *   knobs[0] Low   knobs[1] Mid   knobs[2] High   knobs[3] Level (50 = unity)
 */
#include "vfx1_module.h"

static float l1[2], l2[2];
static float k1, k2;

void Init(const float *knobs, const uint32_t *beat_ms)
{
    (void)knobs; (void)beat_ms;
    l1[0] = l1[1] = l2[0] = l2[1] = 0.0f;
    k1 = 1.0f - gp_exp2f(-1.442695f * 6.2832f * 250.0f / VFX1_RATE);
    k2 = 1.0f - gp_exp2f(-1.442695f * 6.2832f * 2500.0f / VFX1_RATE);
}

void Process(float *io, uint16_t nframes, const float *knobs, float *aux,
             const uint8_t *enabled, const uint32_t *beat_ms, void *extra)
{
    (void)aux; (void)beat_ms; (void)extra;
    if (!*enabled)
        return;
    float gl = gp_db_to_gain((knobs[0] - 50.0f) * 0.24f);
    float gm = gp_db_to_gain((knobs[1] - 50.0f) * 0.24f);
    float gh = gp_db_to_gain((knobs[2] - 50.0f) * 0.24f);
    float lv = knobs[3] * 0.02f;
    for (uint16_t i = 0; i < nframes; i++)
        for (int c = 0; c < 2; c++) {
            float x = io[2 * i + c];
            l1[c] += k1 * (x - l1[c]);
            l2[c] += k2 * (x - l2[c]);
            io[2 * i + c] = (gl * l1[c] + gm * (l2[c] - l1[c]) + gh * (x - l2[c])) * lv;
        }
}
