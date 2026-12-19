/* Minimal diagnostic guest for hostfx: halves the signal (-6 dB).
 * One cosmetic knob (Level), no literal pool (0.5 is a VFP immediate), no rodata, no .bss.
 * Purpose: test ONLY the host's load+jump-into-ITCM mechanism on real hardware.
 *   audible at half volume -> mechanism works (the guest ran)
 *   frozen                 -> the jump into copied ITCM code faults on silicon
 *   unchanged/bypass       -> the host never loaded a guest
 */
#include "vfx1_module.h"

VFX1_INIT(Init)
{
    (void)knobs; (void)beat_ms;
}

VFX1_PROCESS(Process)
{
    (void)knobs; (void)aux; (void)beat_ms; (void)extra;
    if (!*enabled)                              /* the block is off: transparent, like every effect */
        return;
    for (uint16_t i = 0; i < nframes * 2u; i++)
        io[i] = io[i] * 0.5f;
}
