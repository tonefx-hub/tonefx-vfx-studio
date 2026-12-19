/* VFX (docs/vfx.md "No boot"): effects installed in slots become real entries of the effect lists, added at boot. The container and
 * the commands are the ones of the VFX specification (vfx-guitar-plugin-spec, spec/06-container.md and 08-transport.md); the record of
 * the gp150 target, ABI 1, is a library entry.
 *
 * The addresses depend on the model: core/targets.py has them, listext.py passes the ones used here as -DVFX_... . Those in the comments
 * below are the GP-150's.
 *
 * The app keeps the effect lists in RAM: the library is copied from the flash (0x60800000) to SDRAM by lib_init (0x3f4c, one caller: the
 * boot at 0x26d9c, right before the first preset load), which sets L = *0x20258514 and turns the offsets of its index into pointers:
 * L+0x14 the number of menus, L+0x18+4m the table of menu m, table[0] the count, table[1..] the entries. Every reader (the count 0x40ec,
 * the getter 0x3f20, the loader 0x410c, the fxid lookup 0x4084 of the preset load) goes through those tables, so a table of our own that
 * holds the factory entries and then ours makes our entries effects like any other. A preset keeps the fxid of each block (B+0x284+4m)
 * and the preset load looks the index up by fxid, so adding entries never moves a preset.
 *
 * A guest here is a whole library entry (what sdk.build makes of a manifest for the firmware: code linked at the block's window, knobs,
 * name, cost, fxid), in a VFX version 5 container at the start of a slot. VFX slots 1..N are the NAM slots 1..N (N = 20, or what
 * namslots.py patched into the app) and N+1..N+50 the user SnapTone slots 51..100. A container larger than a slot is stored in parts,
 * one per slot (spec/06-container.md "Parts"), and put together here. The loader copies the code into the window like a factory
 * effect's. Nothing of it runs here: this only copies and links.
 *
 * The hook: the first 8 bytes of lib_init become `ldr.w pc,[pc,#0]` + the address of vfx_lib_init; lib_orig runs the instructions they
 * held and goes on at 0x3f56. Runs from the flash (XIP), no RAM of its own (no .data/.bss); its work lists are in the SDRAM area.
 *
 * Where it runs: only the few functions of section .boot run from the flash. The hook (vfx_boot) copies everything else to the first
 * VFX_RAM_ROOM bytes of our SDRAM area and goes on there, and the MIDI table points at a flash stub that only jumps into that copy.
 * Why: the first version ran command 0x1000 from the flash, and a GP-150 stored the slot and froze before it could answer (2026-12-01).
 * The likely cause, not confirmed, is going back to code in the flash right after writing it; the app's own upload handler runs from RAM,
 * and the emulator replaces the flash driver, so it could not show it. No .data / .bss.
 */
#include <stdint.h>

#if !defined(VFX_L_PTR) || !defined(VFX_LIB_RESUME) || !defined(VFX_NAM_PTR) || !defined(VFX_SNAP_PTR) || !defined(VFX_NAM_RESUME) || !defined(VFX_SNAP_RESUME) || !defined(VFX_LIB_SET) || !defined(VFX_LIB_SET_RESUME) || !defined(VFX_PRESET) || !defined(VFX_AREA) || \
    !defined(VFX_AREA_END) || !defined(VFX_APP_MALLOC) || !defined(VFX_APP_FREE) || !defined(VFX_APP_REPLY) || \
    !defined(VFX_DELAY_MS) || !defined(VFX_PERIPH_1D) || !defined(VFX_PERIPH_ON) || !defined(VFX_PERIPH_0D) || !defined(VFX_PERIPH_0C) || \
    !defined(VFX_PERIPH_0E) || !defined(VFX_RESTART_BASE) || !defined(VFX_RESTART_OFF) || !defined(VFX_RESTART_BUF) || \
    !defined(VFX_RESTART_BUF_SIZE) || !defined(VFX_NAM_STORE) || !defined(VFX_SNAP_STORE) || !defined(VFX_NAM_EMPTY) || \
    !defined(VFX_SNAP_EMPTY) || !defined(VFX_NAM_NAME) || !defined(VFX_SNAP_NAME) || !defined(VFX_STATE_LOCK) || \
    !defined(VFX_STATE_UNLOCK) || !defined(VFX_PRESET_STATE) || !defined(VFX_WINDOWS)
#error "build it through listext.py: the addresses of the model come from core/targets.py"
#endif
#define STR_(x)      #x
#define STR(x)       STR_(x)
#define THUMB(a)     ((a) | 1u)

#define L_PTR        (*(volatile uint32_t *)VFX_L_PTR)
/* nam_ptr (NAM slot 1..20 -> the .vfx in the XIP flash, the app's fallback if none) and snap_ptr (SnapTone slot 1..100 -> its 4 KB block, a
 * default one if empty) are hooked (the guard, below): this file reads the slots through nam_orig / snap_orig, which skip the guard */
#define FIRST_SNAP   51
#define LAST_SNAP    100
#ifndef VFX_N_NAM
#define VFX_N_NAM    20                                            /* listext.py passes what the app holds (namslots.py) */
#endif
#define N_NAM        VFX_N_NAM
#define N_SLOTS      (N_NAM + LAST_SNAP - FIRST_SNAP + 1)           /* 70 with 20 NAM slots, 150 with 100 */
#define NAM_ROOM     7980u                                         /* the largest container of a NAM slot ... */
#define SNAP_ROOM    4096u                                         /* ... and of a SnapTone one (its 4 KB block) */
#define VFX_RAM_ROOM 0x4000u                               /* the start of our SDRAM: the code that runs from RAM */
#define AREA         (VFX_AREA + VFX_RAM_ROOM)             /* the rest of 1 MB with no use found (docs/vfx.md): the copies of the entries and the new tables */
#define RAM_MAGIC    0x4D525856u                           /* "VXRM": the first word of the copy, written last */
#define RAM_MAGIC_N  0x4D525856                            /* the same, for the assembler */
#define AREA_END     VFX_AREA_END
#define VFX_MAGIC    0x00584656u                           /* "VFX\0" */
#define VFX_VERSION  5u
#define HDR          64u                                   /* the header of version 5; a later one may be longer */
#define PART_MAGIC   0x50584656u                           /* "VFXP": a part of a container larger than a slot */
#define PART_VERSION 1u
#define PART_HDR     80u                                   /* the container's header, then index, count, size and crc of the whole */
#define MAX_PARTS    8u
#define MAX_BIG      32000u                                /* the largest container in parts */
#define ABI          1u
#define ENT_MAGIC    0xFFAA55AAu
#define ENT_META     0x34u
#define ENT_BASE     0x18u                                 /* the address the code of an entry is linked at: the block's window */
#define ENT_MIN      0x60u
#define MAX_GUESTS   128                                   /* in the whole pedal */
#define MAX_MENU     12
#define N_BLOCKS     9
#ifndef BLOCK_MASK
#define BLOCK_MASK   0x7B7u                                /* PRE WAH DST AMP NR EQ MOD DLY RVB: not NS (3), CAB (6), VOL (11) */
#endif

/* status of command 0x1000 (spec/08-transport.md); 0 = stored. check() returns the same numbers */
#define ST_SLOT      1
#define ST_SIZE      2
#define ST_FORMAT    3
#define ST_CRC       4
#define ST_TARGET    5
#define ST_BLOCK     6
#define ST_WRITE     7
#define ST_RECORD    8

/* ---- in the flash: the boot copy and the MIDI stub --------------------------------------------------------------------------------------- */
#define DCCMVAU      (*(volatile uint32_t *)0xE000EF64u)   /* clean a data cache line to the point of unification */
#define ICIALLU      (*(volatile uint32_t *)0xE000EF50u)   /* invalidate the instruction cache */
#define SYNC()       __asm volatile("dsb\n isb" ::: "memory")

extern const uint32_t __ram_load[], __ram_start[], __ram_end[];          /* the linker script of listext.py */
int vfx_lib_init(uint32_t dst, uint32_t max, uint32_t src);
int vfx_midi(const uint8_t *msg, int len, int mode);
__attribute__((section(".ramhead"), used)) const uint32_t ram_magic = RAM_MAGIC;

/* the app's SDRAM is write back: what is copied as data must reach memory before it is fetched as code */
__attribute__((section(".boot"), noinline)) static void ram_clean(uint32_t from, uint32_t to)
{
    SYNC();
    for (uint32_t a = from & ~31u; a < to; a += 32)
        DCCMVAU = a;
    __asm volatile("dsb" ::: "memory");
    ICIALLU = 0;
    SYNC();
}

/* the hook: lib_init's caller lands here */
__attribute__((section(".boot"), used)) int vfx_boot(uint32_t dst, uint32_t max, uint32_t src)
{
    volatile uint32_t *to = (volatile uint32_t *)__ram_start;
    uint32_t words = (uint32_t)(__ram_end - __ram_start);
    to[0] = 0;
    for (uint32_t i = 1; i < words; i++)
        to[i] = __ram_load[i];
    ram_clean((uint32_t)__ram_start, (uint32_t)__ram_end);
    to[0] = __ram_load[0];                                  /* the copy is whole: the stub may jump */
    ram_clean((uint32_t)__ram_start, (uint32_t)__ram_start + 4);
    int (*volatile run)(uint32_t, uint32_t, uint32_t) = vfx_lib_init;
    return run(dst, max, src);
}

/* the MIDI table's entry: a jump, not a call, so the handler returns straight to the app's router. Before the boot copy it answers nothing */
__attribute__((section(".boot"), naked, used)) int vfx_midi_stub(const uint8_t *msg, int len, int mode)
{
    __asm volatile(
        "ldr r3, =__ram_start\n"
        "ldr r3, [r3]\n"
        "ldr ip, =" STR(RAM_MAGIC_N) "\n"
        "cmp r3, ip\n"
        "bne 1f\n"
        "ldr pc, =vfx_midi\n"
        "1: movs r0, #0\n"
        "bx lr\n"
        ".ltorg\n");
}

/* The guard (docs/vfx.md "Captura no bloco NS"): the NS block hands the pointer nam_ptr / snap_ptr returns to its engine as the model of
 * the capture, and only a capture is one: a SnapTone model starts with "VTSI" (the 50 of the factory do), a NAM one with "BMAN". Anything else
 * in a slot (an effect's container, the data of a slot freed by some tool) froze the pedal. The first 8 bytes of both functions become
 * `ldr.w pc,[pc,#0]` + a stub below; the stub goes to the guard in RAM, which asks the app's own function (nam_orig / snap_orig: the 8 bytes
 * it replaced, then the rest of the function) and answers what the function gives for slot 0 when the slot holds data that is not a capture.
 * This only covers a preset that already names such a slot: the choice itself is kept off them (lib_set, below). The bytes are the same in
 * the GP-150 and the GP-180 (the guards of core/targets.py). */
#define NAM_HEAD  ".inst.w 0xf84ded04\n .inst 0x2800\n .inst 0xb08b\n"                 /* str lr,[sp,#-4]! / cmp r0,#0 / sub sp,#0x2c */
#define SNAP_HEAD ".inst 0xb510\n .inst 0x2865\n .inst 0x4604\n .inst 0xb08a\n"          /* push {r4,lr} / cmp r0,#0x65 / mov r4,r0 / sub sp,#0x28 */
uint32_t vfx_nam_guard(int slot);
uint32_t vfx_snap_guard(int slot);

/* before the boot copy there is no guard: the function as it was */
__attribute__((section(".boot"), naked, used)) uint32_t vfx_nam_stub(int slot)
{
    __asm volatile(
        "ldr r3, =__ram_start\n"
        "ldr r3, [r3]\n"
        "ldr ip, =" STR(RAM_MAGIC_N) "\n"
        "cmp r3, ip\n"
        "bne 1f\n"
        "ldr pc, =vfx_nam_guard\n"
        "1:\n" NAM_HEAD
        "ldr pc, =" STR(VFX_NAM_RESUME) "+1\n"
        ".ltorg\n");
}

__attribute__((section(".boot"), naked, used)) uint32_t vfx_snap_stub(int slot)
{
    __asm volatile(
        "ldr r3, =__ram_start\n"
        "ldr r3, [r3]\n"
        "ldr ip, =" STR(RAM_MAGIC_N) "\n"
        "cmp r3, ip\n"
        "bne 1f\n"
        "ldr pc, =vfx_snap_guard\n"
        "1:\n" SNAP_HEAD
        "ldr pc, =" STR(VFX_SNAP_RESUME) "+1\n"
        ".ltorg\n");
}

/* The hiding of the NS slots (docs/vfx.md): lib_set (what the Effect encoder and the editor's effect command call: menu, index, flag) is hooked
 * the same way; for the NS block it moves a choice that would land on a slot with no capture (an effect, data that is not a model, an empty
 * slot) to the next capture in the direction of the change. */
#define SET_HEAD  ".inst.w 0xe92d4ff0\n .inst 0x280c\n .inst 0x4616\n"                  /* push.w {r4-r8,sb,sl,fp,lr} / cmp r0,#0xc / mov r6,r2 */
void vfx_set_guard(unsigned menu, unsigned index, unsigned flag);

__attribute__((section(".boot"), naked, used)) void vfx_set_stub(unsigned menu, unsigned index, unsigned flag)
{
    __asm volatile(
        "ldr r3, =__ram_start\n"
        "ldr r3, [r3]\n"
        "ldr ip, =" STR(RAM_MAGIC_N) "\n"
        "cmp r3, ip\n"
        "bne 1f\n"
        "ldr pc, =vfx_set_guard\n"
        "1:\n" SET_HEAD
        "ldr pc, =" STR(VFX_LIB_SET_RESUME) "+1\n"
        ".ltorg\n");
}

/* ---- from here on: in RAM ---------------------------------------------------------------------------------------------------------------- */
typedef struct {
    uint32_t magic;
    uint16_t version, header;
    uint32_t total, crc;
    char target[16];
    uint16_t abi;
    uint8_t block, flags;
    uint32_t id;
    char name[24];
} vfx5_t;
_Static_assert(sizeof(vfx5_t) == HDR, "the container header is 64 bytes");

typedef struct {
    vfx5_t h;                       /* magic "VFXP", version 1, total and crc of this part; the rest as in the whole container */
    uint8_t index, count;           /* 0..count-1 */
    uint16_t zero;
    uint32_t size, whole_crc;       /* of the whole container: what tells the parts of one effect from another's */
    uint32_t zero2;
} part_t;
_Static_assert(sizeof(part_t) == PART_HDR, "the part header is 80 bytes");

/* the canonical blocks (gate, pre, wah, drive, amp, eq, mod, delay, reverb) -> the pedal's menus */
static const uint8_t BLOCK_MENU[N_BLOCKS] = {5, 0, 1, 2, 4, 7, 8, 9, 10};
/* where the code of each menu's effects is linked (0: none): an entry of a block must name its window */
static const uint32_t WINDOW[MAX_MENU] = {VFX_WINDOWS};

static void copy32(uint32_t d, uint32_t s, uint32_t n)        /* n and both addresses are multiples of 4 */
{
    for (uint32_t i = 0; i < n; i += 4)
        *(volatile uint32_t *)(d + i) = *(const volatile uint32_t *)(s + i);
}

__attribute__((naked, used)) int lib_orig(uint32_t dst, uint32_t max, uint32_t src)
{
    __asm volatile(
        "push.w {r4, r5, r6, r7, r8, r9, r10, lr}\n"       /* 0x3f4c */
        "ldr r5, =" STR(VFX_L_PTR) "\n"                     /* 0x3f50: ldr r5, [pc, #0x110] (the literal at 0x4064) */
        "mov.w ip, #0\n"                                    /* 0x3f52 */
        "ldr r6, =" STR(VFX_LIB_RESUME) "+1\n"              /* r6: the next instruction there (0x3f56, ldr r6) loads it anyway */
        "bx r6\n"
        ".ltorg\n");
}

/* the app's functions without the guard: what they replaced, then on at their 9th byte */
__attribute__((naked, used)) uint32_t nam_orig(int slot)
{
    __asm volatile(NAM_HEAD "ldr r3, =" STR(VFX_NAM_RESUME) "+1\n bx r3\n .ltorg\n");
}

__attribute__((naked, used)) uint32_t snap_orig(int slot)
{
    __asm volatile(SNAP_HEAD "ldr r3, =" STR(VFX_SNAP_RESUME) "+1\n bx r3\n .ltorg\n");
}

__attribute__((naked, used)) void lib_set_orig(unsigned menu, unsigned index, unsigned flag)
{
    __asm volatile(SET_HEAD "ldr r3, =" STR(VFX_LIB_SET_RESUME) "+1\n bx r3\n .ltorg\n");
}

static uint32_t rd(uint32_t a) { return *(const volatile uint32_t *)a; }

static int in_xip(uint32_t a, uint32_t n)        /* readable: the XIP flash (the pedal's slots) or the SDRAM (the emulator's), never wrapping */
{
    if (n > 0x01000000u || a + n < a)
        return 0;
    return (a >= 0x60000000u && a + n <= 0x61000000u) || (a >= 0x80000000u && a + n <= 0x82000000u);
}

#define NAM_MODEL    0x4E414D42u                           /* "BMAN": a NAM capture (.namb) */
#define SNAP_MODEL   0x49535456u                           /* "VTSI": a SnapTone capture */

static int is_model(uint32_t p, uint32_t magic) { return in_xip(p, 4) && !(p & 3) && rd(p) == magic; }

/* data in the flash (a slot's) that is not a capture: what slot 0 gets instead. The app's own answers for none (its default model, in the
 * OCRAM) or an empty NAM slot (0) are left as they are */
static uint32_t ns_model(uint32_t p, int slot, uint32_t magic, uint32_t (*orig)(int))
{
    return slot > 0 && in_xip(p, 4) && !is_model(p, magic) ? orig(0) : p;
}

__attribute__((used, noinline)) uint32_t vfx_nam_guard(int slot) { return ns_model(nam_orig(slot), slot, NAM_MODEL, nam_orig); }
__attribute__((used, noinline)) uint32_t vfx_snap_guard(int slot) { return ns_model(snap_orig(slot), slot, SNAP_MODEL, snap_orig); }

/* a choice the NS engine can take: slot 0 (none), or an occupied slot that holds a capture */
#define NAM_EMPTY    ((int (*)(int))THUMB(VFX_NAM_EMPTY))        /* NAM slot -> 1 if empty */
#define SNAP_EMPTY   ((int (*)(int))THUMB(VFX_SNAP_EMPTY))       /* SnapTone slot -> 1 if empty */
#define NS_MENU      3
#define PRESET_SLOT  (*(volatile uint8_t *)(VFX_PRESET + 0x19eeu + NS_MENU))   /* the NS block's capture */
#define PRESET_MODE  (*(volatile uint16_t *)(VFX_PRESET + 0x648u))               /* 1: NAM (slots 1..20), 0: Snaptone (0..100) */

static int takeable(int nam, int slot)
{
    if (slot == 0)
        return 1;
    if (nam)
        return slot <= N_NAM && !NAM_EMPTY(slot) && is_model(nam_orig(slot), NAM_MODEL);
    return slot <= LAST_SNAP && !SNAP_EMPTY(slot) && is_model(snap_orig(slot), SNAP_MODEL);
}

__attribute__((used, noinline)) void vfx_set_guard(unsigned menu, unsigned index, unsigned flag)
{
    if (menu == NS_MENU) {
        int nam = PRESET_MODE == 1, max = nam ? N_NAM : LAST_SNAP, i = (int)index;
        if (index > (unsigned)max)                                     /* the editor's id -> index lookup gives 0xffff for an id it does not find;
                                                                       * the app refuses it too (its count check), this keeps the guard below in range */
            return;
        if (!takeable(nam, i)) {
            int step = i > (int)PRESET_SLOT ? 1 : -1;
            for (;;) {
                i += step;
                if (i < 1) { i = 0; break; }                           /* down to "none" */
                if (i > max)
                    return;                                            /* nothing to land on in that direction: the capture stays */
                if (takeable(nam, i))
                    break;
            }
            index = (unsigned)i;
        }
    }
    lib_set_orig(menu, index, flag);
}

static uint32_t crc_step(uint32_t c, uint32_t b)
{
    c ^= b;
    for (int k = 0; k < 8; k++)
        c = (c >> 1) ^ (0xEDB88320u & (uint32_t)(-(int32_t)(c & 1)));
    return c;
}

/* zlib crc32 of a container, its crc field (bytes 12..15) taken as zero */
static uint32_t crc_container(const uint8_t *p, uint32_t n)
{
    uint32_t c = 0xFFFFFFFFu;
    for (uint32_t i = 0; i < n; i++)
        c = crc_step(c, i - 12u < 4u ? 0u : p[i]);
    return ~c;
}

/* the fxid of an entry (meta + 0) */
static uint32_t ent_id(uint32_t e) { return rd(e + ENT_META); }

/* the lists are up (L): the table of `menu`, 0 otherwise */
static uint32_t table_of(uint32_t menu)
{
    uint32_t L = L_PTR;
    return L && menu < MAX_MENU && rd(L + 0x14) == MAX_MENU ? rd(L + 0x18 + 4u * menu) : 0;
}

/* a whole container in RAM (word aligned), `n` bytes, for a slot that holds `room`: 0 if good, else the status */
static int check(const uint8_t *c, uint32_t n, uint32_t room)
{
    const vfx5_t *h = (const vfx5_t *)c;
    if (n < HDR || h->magic != VFX_MAGIC || h->version != VFX_VERSION || h->header < HDR || (h->header & 3) || h->header > n ||
        h->total != n || (n & 3))
        return ST_FORMAT;
    if (n > room)
        return ST_SIZE;
    if (crc_container(c, n) != h->crc)
        return ST_CRC;
    static const char target[16] = "gp150";
    for (int i = 0; i < 16; i++)
        if (h->target[i] != target[i])
            return ST_TARGET;
    if (h->abi != ABI)
        return ST_TARGET;
    if (h->block >= N_BLOCKS || h->flags || !((BLOCK_MASK >> BLOCK_MENU[h->block]) & 1))
        return ST_BLOCK;
    uint32_t e = (uint32_t)c + h->header, len = n - h->header;
    if (len < ENT_MIN || rd(e + 4) != len || rd(e + 0x10) != ENT_META || rd(e + 0x24) != ENT_MAGIC || ent_id(e) != h->id)
        return ST_RECORD;
    if (rd(e + ENT_BASE) != WINDOW[BLOCK_MENU[h->block]])          /* code linked for another block (or firmware) would not run */
        return ST_RECORD;
    return 0;
}

/* a part in RAM (word aligned), `n` bytes, for a slot that holds `room`: 0 if good, else the status. The record is only checked
 * once the whole is put together, at boot */
static int check_part(const uint8_t *c, uint32_t n, uint32_t room)
{
    const part_t *p = (const part_t *)c;
    const vfx5_t *h = &p->h;
    if (n < PART_HDR || h->magic != PART_MAGIC || h->version != PART_VERSION || h->header < PART_HDR || (h->header & 3) || h->header >= n ||
        h->total != n || (n & 3))
        return ST_FORMAT;
    if (n > room)
        return ST_SIZE;
    if (crc_container(c, n) != h->crc)
        return ST_CRC;
    static const char target[16] = "gp150";
    for (int i = 0; i < 16; i++)
        if (h->target[i] != target[i])
            return ST_TARGET;
    if (h->abi != ABI)
        return ST_TARGET;
    if (h->block >= N_BLOCKS || h->flags || !((BLOCK_MASK >> BLOCK_MENU[h->block]) & 1))
        return ST_BLOCK;
    if (p->count < 2 || p->count > MAX_PARTS || p->index >= p->count || p->zero || p->zero2 || (p->size & 3) || p->size < HDR)
        return ST_FORMAT;
    if (p->size > MAX_BIG || n - h->header > p->size)
        return ST_SIZE;
    return 0;
}

/* VFX slot 1..N_SLOTS -> its data in the XIP flash (or what the app hands out for an empty one) */
static uint32_t slot_ptr(uint32_t slot) { return slot <= N_NAM ? nam_orig((int)slot) : snap_orig((int)(FIRST_SNAP + slot - N_NAM - 1)); }
static uint32_t slot_room(uint32_t slot) { return slot <= N_NAM ? NAM_ROOM : SNAP_ROOM; }

/* the part in `slot` if its header says it is one of `n` readable bytes, else 0 */
static const part_t *part_at(uint32_t slot, uint32_t *n)
{
    uint32_t p = slot_ptr(slot);
    if (!in_xip(p, PART_HDR) || (p & 3) || rd(p) != PART_MAGIC)
        return 0;
    const part_t *q = (const part_t *)p;
    *n = q->h.total;
    return *n > PART_HDR && *n <= slot_room(slot) && !(*n & 3) && in_xip(p, *n) && q->h.header >= PART_HDR && !(q->h.header & 3) &&
           q->h.header < *n ? q : 0;
}

/* the first part is in `slot`: the whole container put together at `at` (room up to `end`), the other parts found by identifier,
 * size and crc of the whole, in any slots. Its size, or 0 when a part is missing or does not fit */
static uint32_t join(uint32_t slot, uint32_t at, uint32_t end)
{
    uint32_t n, got = 0;
    const part_t *first = part_at(slot, &n);
    if (!first || first->index != 0 || first->count < 2 || first->count > MAX_PARTS || first->size > MAX_BIG || (first->size & 3) ||
        first->size < HDR || at + first->size > end)
        return 0;
    for (uint32_t i = 0; i < first->count; i++) {
        const part_t *q = i ? 0 : first;
        for (uint32_t s = 1; i && !q && s <= N_SLOTS; s++) {
            const part_t *c = part_at(s, &n);
            if (c && c->index == i && c->count == first->count && c->h.id == first->h.id && c->size == first->size &&
                c->whole_crc == first->whole_crc)
                q = c;
        }
        if (!q)
            return 0;
        uint32_t len = q->h.total - q->h.header;
        if (len > first->size - got)
            return 0;
        copy32(at + got, (uint32_t)q + q->h.header, len);
        got += len;
    }
    return got == first->size && ((const vfx5_t *)at)->crc == first->whole_crc ? got : 0;
}

/* the container of slot `slot` (whole, or the first part of one) copied to *at, if it is a good one; its menu, or -1 */
static int take(uint32_t slot, uint32_t room_end, uint32_t *at, uint32_t keep, uint32_t *entry)
{
    uint32_t p = slot_ptr(slot), room = slot_room(slot), n;
    if (!in_xip(p, HDR) || (p & 3))
        return -1;
    if (rd(p) == PART_MAGIC) {
        n = join(slot, *at, room_end - keep);
        room = MAX_BIG;
        if (!n)
            return -1;
    } else {
        if (rd(p) != VFX_MAGIC)
            return -1;
        n = rd(p + 8);
        if (n < HDR || n > room || (n & 3) || !in_xip(p, n) || *at + n > room_end - keep)
            return -1;
        copy32(*at, p, n);               /* checked over the SDRAM copy: the flash is not cached */
    }
    if (check((const uint8_t *)*at, n, room))
        return -1;
    const vfx5_t *h = (const vfx5_t *)*at;
    *entry = *at + h->header;
    return BLOCK_MENU[h->block];
}

__attribute__((used, noinline)) int vfx_lib_init(uint32_t dst, uint32_t max, uint32_t src)
{
    int r = lib_orig(dst, max, src);
    uint32_t L = L_PTR;
    if (r != 0 || L == 0 || rd(L + 0x14) != MAX_MENU)
        return r;
    uint32_t *ent = (uint32_t *)AREA;                              /* the work lists, then the copies */
    uint8_t *menu = (uint8_t *)(AREA + 4u * MAX_GUESTS);
    int n = 0;
    uint32_t at = AREA + 8u * MAX_GUESTS;
    const uint32_t tables = 4u * (MAX_MENU + 1u) * 64u;           /* room kept at the end for the new tables (factory counts are < 64 + guests) */
    for (uint32_t slot = 1; slot <= N_SLOTS && n < MAX_GUESTS; slot++) {
        uint32_t e;
        int m = take(slot, AREA_END, &at, tables, &e);
        if (m < 0)
            continue;
        uint32_t T = rd(L + 0x18 + 4u * (uint32_t)m), cnt = rd(T), id = ent_id(e), dup = 0;
        for (uint32_t i = 0; i < cnt && !dup; i++)                /* an fxid the list already has: the factory one (or an earlier slot) wins */
            dup = ent_id(rd(T + 4 + 4 * i)) == id;
        for (int i = 0; i < n && !dup; i++)
            dup = menu[i] == m && ent_id(ent[i]) == id;
        if (dup)
            continue;
        ent[n] = e;
        menu[n] = (uint8_t)m;
        n++;
        at = e + rd(e + 4);
    }
    at = (at + 15u) & ~15u;
    for (int m = 0; m < MAX_MENU; m++) {
        int g = 0;
        for (int i = 0; i < n; i++)
            g += menu[i] == m;
        if (!g)
            continue;
        uint32_t T = rd(L + 0x18 + 4u * (uint32_t)m), cnt = rd(T);
        uint32_t need = 4u * (1u + cnt + (uint32_t)g);
        if (at + need > AREA_END)
            break;
        volatile uint32_t *t = (volatile uint32_t *)at;
        for (uint32_t i = 0; i < cnt; i++)
            t[1 + i] = rd(T + 4 + 4 * i);
        uint32_t c = cnt;
        for (int i = 0; i < n; i++) {                              /* ours after the factory ones, by fxid (insertion) */
            if (menu[i] != m)
                continue;
            uint32_t id = ent_id(ent[i]), j = c;
            while (j > cnt && ent_id(t[j]) > id) {
                t[j + 1] = t[j];
                j--;
            }
            t[j + 1] = ent[i];
            c++;
        }
        t[0] = c;
        *(volatile uint32_t *)(L + 0x18 + 4u * (uint32_t)m) = at;   /* last: the list grows in one store */
        at += need;
    }
    return r;
}

#define R8(a)            (*(volatile uint8_t *)(a))

/* ---- MIDI -------------------------------------------------------------------------------------------------------------------------------
 * The 0x10xx family of the protocol is routed by 0x82fc through the table at 0x30ad0, indexed by (cmd >> 4) & 0xff; its entry 0 (0x100x) is
 * empty in V1.1.1 and the build puts vfx_midi there. The commands are the specification's (spec/08-transport.md):
 *     0x1000 set    [u16 slot][u16 0][container]    -> [u16 status][u16 slot], after the slot is written
 *     0x1001 query  [u8 block][u8 0][u16 index]     -> the effect, in the layout every pedal uses
 *     0x1002 set    "VFXR"                          -> [u16 status], then the pedal restarts
 *     0x1003 query                                  -> the pedal and its slots
 * A message is [P][T][u16 cmd][u16 cmd][u16 length][arguments]; the reply is [03][01][cmd][cmd][length][arguments]. Replies leave only
 * after the app's 0x1070 warm-up. Built and sent like the app's own replies (the SnapTone names, 0x1b7e0). */
#define APP_MALLOC   ((uint8_t *(*)(uint32_t))THUMB(VFX_APP_MALLOC))
#define APP_FREE     ((void (*)(void *))THUMB(VFX_APP_FREE))
#define APP_REPLY    ((void (*)(void *, uint32_t, uint32_t))THUMB(VFX_APP_REPLY))
#define STORE_NAM    ((int (*)(int, const char *, const void *, uint32_t))THUMB(VFX_NAM_STORE))
#define STORE_SNAP   ((int (*)(int, const char *, const void *, uint32_t))THUMB(VFX_SNAP_STORE))
#define NAM_EMPTY    ((int (*)(int))THUMB(VFX_NAM_EMPTY))
#define SNAP_EMPTY   ((int (*)(int))THUMB(VFX_SNAP_EMPTY))
#define NAM_NAME     ((int (*)(int, char *, int))THUMB(VFX_NAM_NAME))
#define SNAP_NAME    ((int (*)(int, char *, int))THUMB(VFX_SNAP_NAME))
#define LOCK         ((uint32_t (*)(void))THUMB(VFX_STATE_LOCK))
#define UNLOCK       ((void (*)(uint32_t))THUMB(VFX_STATE_UNLOCK))
#define CMD_WRITE    0x1000u
#define CMD_ENTRY    0x1001u
#define CMD_INFO     0x1003u
#define MAX_META     0x700u
#define MAX_KNOBS    15u
#define SLOT_REC     40u

/* a reply with room for `n` bytes of arguments -> where they go (zeroed), 0 without memory */
static uint8_t *reply_new(uint32_t cmd, uint32_t n)
{
    uint8_t *r = APP_MALLOC(8u + n);
    if (!r)
        return 0;
    r[0] = 3;
    r[1] = 1;
    r[2] = r[4] = (uint8_t)cmd;
    r[3] = r[5] = (uint8_t)(cmd >> 8);
    r[6] = (uint8_t)n;
    r[7] = (uint8_t)(n >> 8);
    for (volatile uint8_t *p = r + 8; p < r + 8 + n; p++)
        *p = 0;
    return r + 8;
}

static void reply_send(uint8_t *args, uint32_t n)
{
    APP_REPLY(args - 8, 8u + n, 3);
    APP_FREE(args - 8);
}

static void put16(uint8_t *p, uint32_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
static void put32(uint8_t *p, uint32_t v) { put16(p, v); put16(p + 2, v >> 16); }

/* ---- 0x1000: store a container ---- */
static int store(uint32_t slot, const uint8_t *c, uint32_t n)
{
    if (slot < 1 || slot > N_SLOTS)
        return ST_SLOT;
    int st = n >= 4 && *(const uint32_t *)c == PART_MAGIC ? check_part(c, n, slot_room(slot)) : check(c, n, slot_room(slot));
    if (st)
        return st;
    char name[16];                                       /* the slot's name: "@" + the container's, as the factory lists show it */
    const char *own = ((const vfx5_t *)c)->name;
    int k = 0;
    if (own[0] != '@')
        name[k++] = '@';
    for (int i = 0; k < 15 && i < 23 && own[i]; i++)
        name[k++] = own[i];
    while (k < 16)
        ((volatile char *)name)[k++] = 0;
    int r = slot <= N_NAM ? STORE_NAM((int)slot, name, c, n) : STORE_SNAP((int)(FIRST_SNAP + slot - N_NAM - 1), name, c, n);
    if (r)
        return ST_WRITE;
    uint32_t key = LOCK();                               /* as the app after storing a slot: reload the preset */
    R8(VFX_PRESET_STATE + 0xfefu) = 2;
    R8(VFX_PRESET_STATE + 0xff6u) = 1;
    R8(VFX_PRESET_STATE + 0xff0u) = 1;
    UNLOCK(key);
    return 0;
}

static void vfx_write(const uint8_t *args, uint32_t n)
{
    uint32_t slot = (uint32_t)(args[0] | args[1] << 8);
    int st = store(slot, args + 4, n - 4);
    uint8_t *r = reply_new(CMD_WRITE, 4);
    if (!r)
        return;
    put16(r, (uint32_t)st);
    put16(r + 2, slot);
    reply_send(r, 4);
}

/* ---- 0x1001: an effect in the common layout ---- */
typedef struct { uint8_t *p; uint32_t n; } out_t;       /* p == 0: only count */

static void o8(out_t *o, uint32_t b)
{
    if (o->p)
        o->p[o->n] = (uint8_t)b;
    o->n++;
}

/* the text at offset `off` of the entry (inside its first `limit` bytes), up to `max` characters, without trailing spaces */
static void otext(out_t *o, uint32_t e, uint32_t off, uint32_t limit, uint32_t max)
{
    const uint8_t *s = (const uint8_t *)e;
    uint32_t n = 0;
    while (n < max && off < limit && n < limit - off && s[off + n])
        n++;
    while (n && s[off + n - 1] == ' ')
        n--;
    for (uint32_t i = 0; i < n; i++)
        o8(o, s[off + i]);
    o8(o, 0);
}

/* the unit of a display code (f3), enum vfx_unit: 1 percent, 2 dB, 3 ms, 4 Hz, 8 s */
static uint32_t unit_of(uint32_t f3)
{
    switch (f3) {
    case 163: case 30: return 1;
    case 39: case 57: return 2;
    case 25: case 63: case 115: return 3;
    case 34: case 35: case 106: case 22: case 23: return 4;
    case 183: return 8;
    default: return 0;
    }
}

static void describe(out_t *o, uint32_t e, uint32_t block)
{
    uint32_t limit = rd(e + 8);                                    /* code_off: everything before the code */
    if (rd(e + 0x24) != ENT_MAGIC || limit > MAX_META || limit > rd(e + 4) || limit < ENT_META + 0x18u)
        return;
    const uint8_t *s = (const uint8_t *)e;
    uint32_t id = ent_id(e), cost = rd(e + ENT_META + 0x10) & 0xffffu, knobs = rd(e + ENT_META + 0x10) >> 16, po = rd(e + ENT_META + 0x14);
    if (knobs > MAX_KNOBS)
        knobs = MAX_KNOBS;
    if (po > limit || 24u * knobs > limit - po)
        knobs = 0;
    for (int i = 0; i < 4; i++)
        o8(o, id >> (8 * i));
    o8(o, block);
    o8(o, cost > 100 ? 100 : cost);
    o8(o, knobs);
    o8(o, 0);                                                      /* tail: the record does not keep it */
    otext(o, e, rd(e + ENT_META + 4), limit, 23);
    otext(o, e, rd(e + ENT_META + 8), limit, 11);
    for (uint32_t i = 0; i < knobs; i++) {
        const uint8_t *k = s + po + 24u * i;                       /* u32 name, 4 floats, u8 position, f1, f2, f3 */
        uint32_t f2 = k[22], f3 = k[23], sync = 0xFF, flags = f3 == 0 ? 2u : 0u;
        if ((f2 & 0xF0u) == 0x10u && (f2 & 0x0Fu) < knobs && (f2 & 0x0Fu) != i) {
            sync = f2 & 0x0Fu;
            flags |= 1u;
        }
        otext(o, e, rd((uint32_t)k), limit, 11);
        for (int b = 4; b < 20; b++)
            o8(o, k[b]);
        o8(o, k[20]);
        o8(o, unit_of(f3));
        o8(o, flags);
        o8(o, sync);
        o8(o, 0);                                                  /* no suffix */
        o8(o, 0);                                                  /* option names: the record does not keep them */
    }
}

static void vfx_entry(const uint8_t *args)
{
    uint32_t block = args[0], index = (uint32_t)(args[2] | args[3] << 8), count = 0, e = 0;
    if (block >= N_BLOCKS)
        return;
    uint32_t T = table_of(BLOCK_MENU[block]);
    if (T) {
        count = rd(T);
        if (index < count)
            e = rd(T + 4 + 4 * index);
    }
    out_t o = {0, 0};
    if (e)
        describe(&o, e, block);
    uint32_t n = 8u + o.n;
    uint8_t *r = reply_new(CMD_ENTRY, n);
    if (!r)
        return;
    r[0] = (uint8_t)block;
    r[1] = (uint8_t)(e >= AREA && e < AREA_END);
    put16(r + 2, index);
    put16(r + 4, count);
    if (e) {
        out_t w = {r + 8, 0};
        describe(&w, e, block);
    }
    reply_send(r, n);
}

/* ---- 0x1003: the pedal and its slots ---- */
static void vfx_info(void)
{
    uint32_t n = 24u + N_SLOTS * SLOT_REC;
    uint8_t *r = reply_new(CMD_INFO, n);
    if (!r)
        return;
    put16(r, 1);                                                   /* protocol */
    put16(r + 2, ABI);
    for (int i = 0; i < 5; i++)
        r[4 + i] = (uint8_t)"gp150"[i];
    put16(r + 20, N_SLOTS);
    put16(r + 22, MAX_PARTS);                                      /* a larger container may be sent in up to this many parts */
    for (uint32_t slot = 1; slot <= N_SLOTS; slot++) {
        uint8_t *s = r + 24 + (slot - 1) * SLOT_REC;               /* u16 slot, flags, u32 room, id, u8 block, part, parts, 0, name[24] */
        put16(s, slot);
        put32(s + 4, slot_room(slot));
        int own = slot <= N_NAM ? (int)slot : (int)(FIRST_SNAP + slot - N_NAM - 1);
        if (slot <= N_NAM ? NAM_EMPTY(own) : SNAP_EMPTY(own)) {
            put16(s + 2, 1);
            continue;
        }
        uint32_t p = slot_ptr(slot);
        uint32_t size;
        const part_t *q = part_at(slot, &size);
        if (q || (in_xip(p, HDR) && !(p & 3) && rd(p) == VFX_MAGIC && (rd(p + 4) & 0xffffu) == VFX_VERSION)) {
            const vfx5_t *h = (const vfx5_t *)p;
            if (h->block < N_BLOCKS) {                             /* an effect (or a part of one): what its header says */
                if (q) {
                    put16(s + 2, 2);
                    s[13] = (uint8_t)(q->index + 1);
                    s[14] = q->count;
                }
                put32(s + 8, h->id);
                s[12] = h->block;
                for (int i = 0; i < 23 && h->name[i]; i++)
                    s[16 + i] = (uint8_t)h->name[i];
                continue;
            }
        }
        char name[16];                                             /* something else (a capture): identifier 0, the slot's name */
        for (int i = 0; i < 16; i++)
            ((volatile char *)name)[i] = 0;
        if (slot <= N_NAM)
            NAM_NAME(own, name, 16);
        else
            SNAP_NAME(own, name, 16);
        for (int i = 0; i < 15 && name[i]; i++)
            s[16 + i] = (uint8_t)name[i];
    }
    reply_send(r, n);
}

/* ---- MIDI: restart (docs/vfx.md "Comando MIDI 0x1002") ----------------------------------------------------------------------------------
 * A set (P = 0) 0x1002 whose argument is the 4 bytes "VFXR" gets the reply [03][01][cmd 0x1002][cmd 0x1002][2][status u16 = 0] and the pedal
 * restarts, so that the lists are built again. The app has no command for that. It resets this way: a request in RAM (0xaaaa restart, 0x5a5a
 * bootloader), then its shutdown sequence; a monitor task resets more than 500 ms after seeing the request. app_shutdown_restart copies that
 * sequence from the app (as in its command 0x0070, 0x1a248, which asks for the bootloader) with the restart value; the install checks the app's
 * code against it (listext.py check_shutdown). It takes about 200 ms. */
#define DELAY_MS         ((void (*)(uint32_t))THUMB(VFX_DELAY_MS))
#define PERIPH_1D        ((void (*)(int))THUMB(VFX_PERIPH_1D))
#define PERIPH_ON        ((int (*)(void))THUMB(VFX_PERIPH_ON))
#define PERIPH_0D        ((void (*)(int))THUMB(VFX_PERIPH_0D))
#define PERIPH_0C        ((void (*)(int))THUMB(VFX_PERIPH_0C))
#define PERIPH_0E        ((void (*)(void))THUMB(VFX_PERIPH_0E))
#define REQ_RESTART      0xAAAAu
#define CMD_RESTART      0x1002u
#define RESTART_KEY      0x52584656u                        /* "VFXR" */

static void app_shutdown_restart(void)
{
    *(volatile uint16_t *)(VFX_RESTART_BASE + VFX_RESTART_OFF) = REQ_RESTART;
    *(volatile uint32_t *)VFX_RESTART_BASE = 0;             /* 0.0f */
    PERIPH_1D(0);
    DELAY_MS(50);
    R8(VFX_RESTART_BASE + 0x22u) = 0;
    DELAY_MS(50);
    if (PERIPH_ON()) {
        PERIPH_0D(0);
        DELAY_MS(50);
        PERIPH_0C(0);
    }
    R8(VFX_RESTART_BASE + 0x23u) = 0;
    R8(VFX_RESTART_BASE + 0x24u) = 0;
    PERIPH_0E();
    for (uint32_t i = 0; i < VFX_RESTART_BUF_SIZE; i += 4)
        *(volatile uint32_t *)(VFX_RESTART_BUF + i) = 0;
    R8(VFX_RESTART_BUF + 2u) = 0xff;
    R8(VFX_RESTART_BUF + 3u) = 0xff;
    DELAY_MS(50);
}

static void vfx_restart(void)
{
    uint8_t *r = reply_new(CMD_RESTART, 2);
    if (r)
        reply_send(r, 2);                                   /* before the shutdown: its delays let the reply leave */
    app_shutdown_restart();
}

__attribute__((used)) int vfx_midi(const uint8_t *msg, int len, int mode)
{
    (void)mode;
    if (len < 8)
        return 0;
    uint32_t cmd = (uint32_t)(msg[2] | msg[3] << 8), n = (uint32_t)(msg[6] | msg[7] << 8), p = msg[0] & 3u;
    const uint8_t *args = msg + 8;
    if (n > (uint32_t)len - 8u)
        return 0;
    if (cmd == CMD_WRITE && p == 0 && n >= 4)
        vfx_write(args, n);
    else if (cmd == CMD_ENTRY && p == 3 && n >= 4)
        vfx_entry(args);
    else if (cmd == CMD_RESTART && p == 0 && n >= 4 &&
             (args[0] | args[1] << 8 | args[2] << 16 | (uint32_t)args[3] << 24) == RESTART_KEY)
        vfx_restart();
    else if (cmd == CMD_INFO && p == 3)
        vfx_info();
    return 0;
}
