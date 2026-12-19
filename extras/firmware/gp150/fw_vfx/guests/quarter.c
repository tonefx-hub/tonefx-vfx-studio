/* Second diagnostic guest: quarters the signal (-12 dB). With half.c it tells two guests of the same block apart (tests/test_vfx_blocks.py). */
#include "vfx1_module.h"

VFX1_INIT(Init)
{
    (void)knobs; (void)beat_ms;
}

VFX1_PROCESS(Process)
{
    (void)knobs; (void)aux; (void)beat_ms; (void)extra;
    if (!*enabled)
        return;
    for (uint16_t i = 0; i < nframes * 2u; i++)
        io[i] = io[i] * 0.25f;
}
