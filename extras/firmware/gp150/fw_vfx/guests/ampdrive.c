/* Amp Drive (AMP block): a small preamp: high-pass, gain, soft clip, bass / treble, low-pass (speaker-ish), level.
 *   knobs[0] Gain 0..100   knobs[1] Bass 0..100 (50 flat)   knobs[2] Treble 0..100 (50 flat)   knobs[3] Level 0..100 (50 unity)
 */
#include "vfx1_module.h"

static float hp[2], lb[2], lt[2], lc[2];
static float k_hp, k_lb, k_lt, k_lc;

void Init(const float *knobs, const uint32_t *beat_ms)
{
    (void)knobs; (void)beat_ms;
    for (int c = 0; c < 2; c++) hp[c] = lb[c] = lt[c] = lc[c] = 0.0f;
    k_hp = 1.0f - gp_exp2f(-1.442695f * 6.2832f * 90.0f / VFX1_RATE);
    k_lb = 1.0f - gp_exp2f(-1.442695f * 6.2832f * 250.0f / VFX1_RATE);
    k_lt = 1.0f - gp_exp2f(-1.442695f * 6.2832f * 2500.0f / VFX1_RATE);
    k_lc = 1.0f - gp_exp2f(-1.442695f * 6.2832f * 5500.0f / VFX1_RATE);
}

void Process(float *io, uint16_t nframes, const float *knobs, float *aux,
             const uint8_t *enabled, const uint32_t *beat_ms, void *extra)
{
    (void)aux; (void)beat_ms; (void)extra;
    if (!*enabled)
        return;
    float g = 1.0f + knobs[0] * 0.4f;                      /* 1 .. 41 */
    float tb = (knobs[1] - 50.0f) * 0.03f;                 /* +-1.5 */
    float tt = (knobs[2] - 50.0f) * 0.03f;
    float lv = knobs[3] * 0.02f;
    for (uint16_t i = 0; i < nframes; i++)
        for (int c = 0; c < 2; c++) {
            float x = io[2 * i + c];
            hp[c] += k_hp * (x - hp[c]);
            x = gp_softclip((x - hp[c]) * g);
            lb[c] += k_lb * (x - lb[c]);
            lt[c] += k_lt * (x - lt[c]);
            x += tb * lb[c] + tt * (x - lt[c]);
            lc[c] += k_lc * (x - lc[c]);
            io[2 * i + c] = lc[c] * lv;
        }
}
