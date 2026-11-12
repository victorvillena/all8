/*
 * MODALapp 3.0 (51, arm64) glue for Iron's multi mode: the Carbon editor's Sequencer panel becomes
 * a Multi panel (see modalapp_patch_macos.py --multi and NOTES.md, "MODALapp connection").
 *
 * The Sequencer panel is a SequencerSubTab (a juce::Component shared by all the editors). The Carbon
 * editor gets a Multi page on top of it, as its last child, covering it: it shows and hides with the
 * panel, and hides the sequencer beneath it. The page holds one menu per multi setting, set up as the
 * oscillator section sets up its Core menus (title above, value box below; the header's Linked Seq menu
 * uses the same class in a compact style with its own box colour, which draws black boxes without
 * titles in a panel): Multi, Part, Patch A, Patch B, Mode, Split Note, Split Velo, FX, Arp Part.
 *
 * Iron exchanges the settings with editors as NRPN 37:0-37:9 (its link IDs 0xD0-0xD9; value in
 * CC 38): 0 Part, 1/2 Patch A high/low 7 bits, 3/4 Patch B, 5 Mode, 6 Split Note, 7 Split Velo, 8 FX,
 * 9 Multi on/off, 12 Arp Part (Both, A, B; link ID 0xDC, since 0xDA / 0xDB are taken). A menu change is sent with the editor's NRPN sender; NRPNs from the synth reach
 * multi_midi through the editor's MIDI router and set the menus without sending anything back.
 *
 * The subtab is allocated 0x10 bytes larger (multi_subtab_new) and keeps the page pointer at +0x178,
 * so its resized and destructor hooks can find the page; the other editors' subtabs keep 0 there.
 *
 * The page is a plain juce::Component whose vtable is a copy of juce::Component's (read from the page
 * after the Component constructor) with paint and resized replaced. The copies live in the zero-filled
 * end of __DATA, as does the cache of the last values received.
 *
 * Entry points (installed by modalapp_patch_macos.py):
 *   multi_subtab_new     replaces the SequencerSubTab allocation (operator new(0x178))
 *   multi_attach         replaces the Carbon editor's addChildComponent(subtab)
 *   multi_subtab_resized SequencerSubTab vtable: resized
 *   multi_subtab_dtor    SequencerSubTab vtable: destructor
 *   multi_subtab_delete  SequencerSubTab vtable: deleting destructor
 *   multi_midi           called by the router stub with each CC 99/98/6/38 the Carbon editor gets
 */
#include <stdint.h>

typedef uint8_t u8;
typedef uint32_t u32;
typedef unsigned long size_t;

struct rect { int x, y, w, h; };            /* juce::Rectangle<int>, passed and returned in x0/x1 */
struct string { void *text; };              /* juce::String */

/* ---- app functions (addresses in modalapp_patch_macos.py) ---- */
extern void *op_new(size_t n);
extern void op_delete(void *p);
extern void *component_ctor(void *c);
extern void add_and_make_visible(void *parent, void *child, int z);
extern void add_child(void *parent, void *child, int z);
extern void set_bounds(void *c, struct rect r);
extern struct rect local_bounds(void *c);
extern u32 find_colour(void *c, int id, int inherit);
extern void fill_all(void *g, u32 colour);
extern void string_ctor(struct string *s, const char *text);
extern void string_dtor(struct string *s);
extern void label_set_text(void *label, struct string *s, int notify);
extern void *menu_ctor(void *m);
extern void menu_add_item(void *m, int index, struct string *s);
extern void menu_set(void *m, int notify, double value);
extern void slider_set_range(void *s, double lo, double hi, double step);
extern double slider_value(void *s);
extern void slider_add_listener(void *s, void *listener);
extern void slider_drag_started(void *listener, void *s);
extern void slider_drag_ended(void *listener, void *s);
extern void send_nrpn(void *editor, const u8 *msg, int when);
extern const u8 *midi_data(void *message);
extern void *subtab_dtor_stock(void *t);
extern void subtab_delete_stock(void *t);
extern void subtab_resized_stock(void *t);

/* ---- globals in the zero-filled end of __DATA ---- */
extern void *multi_vtables[];               /* the page's and the listener's vtables, each after two header words */
extern u8 multi_cache[];                    /* last value of each NRPN 37:n, then a "valid" flag */

#define MENU_SIZE      0x2B0
#define MENU_TITLE     0x1C0                /* unique_ptr<Label> */
#define SUBTAB_SIZE    0x178
#define SUBTAB_PAGE    SUBTAB_SIZE
#define EDITOR_SUBTAB  0x2F8                /* unique_ptr<SequencerSubTab> */
#define COMPONENT_SIZE 0xF8
#define VT_SLOTS       51                   /* juce::Component's vtable slots */
#define LISTENER_SLOTS 5                    /* juce::Slider::Listener's */
#define VT_PAINT       31
#define VT_RESIZED     40
#define VT_DELETE      1
#define PANEL_COLOUR   0x21070010           /* the subtab's background */
#define NRPN_MSB       37
#define N_VALUES       13                   /* 37:0-37:12; 10 and 11 aren't the multi's */
#define N_PATCHES      500

enum { V_PART, V_A_HI, V_A_LO, V_B_HI, V_B_LO, V_MODE, V_SPLIT_NOTE, V_SPLIT_VELO, V_FX, V_ON, V_ARP = 12 };
enum { M_ON, M_PART, M_PATCH_A, M_PATCH_B, M_MODE, M_SPLIT_NOTE, M_SPLIT_VELO, M_FX, M_ARP, N_MENUS };

struct page {
    u8 component[COMPONENT_SIZE];
    void *listener;                         /* juce::Slider::Listener: its vtable pointer */
    void *editor;
    void *menu[N_MENUS];
    u8 val[N_VALUES];
    u8 nrpn_msb, nrpn_lsb;
};

#define VT(obj) (*(void ***)(obj))
#define PAGE_OF_LISTENER(l) ((struct page *)((u8 *)(l) - COMPONENT_SIZE))

static void **page_vt(void) { return multi_vtables + 2; }
static void **listener_vt(void) { return multi_vtables + VT_SLOTS + 4; }

static char *put_num(char *out, int n, int digits)
{
    char buf[4];
    int len = 0;
    if (n < 0) {
        *out++ = '-';
        n = -n;
    }
    do {
        buf[len++] = '0' + n % 10;
        n /= 10;
    } while (n || len < digits);
    while (len)
        *out++ = buf[--len];
    *out = 0;
    return out;
}

static void add_item(void *m, int i, const char *text)
{
    struct string s;
    string_ctor(&s, text);
    menu_add_item(m, i, &s);
    string_dtor(&s);
}

/* the menu's entries for setting m, in value order */
static int fill_items(void *m, int which)
{
    char buf[24];
    switch (which) {
    case M_ON:
        add_item(m, 0, "Off");
        add_item(m, 1, "On");
        return 2;
    case M_PART:
    case M_FX:
        add_item(m, 0, "A");
        add_item(m, 1, "B");
        return 2;
    case M_PATCH_A:
    case M_PATCH_B:
        for (int i = 0; i < N_PATCHES; i++) {
            put_num(buf, i, 3);
            add_item(m, i, buf);
        }
        return N_PATCHES;
    case M_MODE:
        add_item(m, 0, "Stack");
        add_item(m, 1, "Key Split");
        add_item(m, 2, "Vel Split");
        add_item(m, 3, "Alternate");
        return 4;
    case M_ARP:
        add_item(m, 0, "Both");
        add_item(m, 1, "A");
        add_item(m, 2, "B");
        return 3;
    case M_SPLIT_NOTE:
        for (int n = 0; n < 128; n++) {
            static const char names[] = "C C#D D#E F F#G G#A A#B ";
            char *p = buf;
            *p++ = names[n % 12 * 2];
            if (names[n % 12 * 2 + 1] != ' ')
                *p++ = names[n % 12 * 2 + 1];
            put_num(p, n / 12 - 1, 1);
            add_item(m, n, buf);
        }
        return 128;
    default:                                 /* M_SPLIT_VELO */
        for (int v = 0; v < 128; v++) {
            put_num(buf, v, 1);
            add_item(m, v, buf);
        }
        return 128;
    }
}

static const char *title(int which)
{
    switch (which) {
    case M_ON: return "Multi";
    case M_PART: return "Part";
    case M_PATCH_A: return "Patch A";
    case M_PATCH_B: return "Patch B";
    case M_MODE: return "Mode";
    case M_SPLIT_NOTE: return "Split Note";
    case M_SPLIT_VELO: return "Split Velo";
    case M_ARP: return "Arp Part";
    default: return "FX";
    }
}

/* the NRPN value index of a menu (Patch A/B: the high half; the low half follows it) */
static int value_of_menu(int which)
{
    switch (which) {
    case M_ON: return V_ON;
    case M_PART: return V_PART;
    case M_PATCH_A: return V_A_HI;
    case M_PATCH_B: return V_B_HI;
    case M_MODE: return V_MODE;
    case M_SPLIT_NOTE: return V_SPLIT_NOTE;
    case M_SPLIT_VELO: return V_SPLIT_VELO;
    case M_ARP: return V_ARP;
    default: return V_FX;
    }
}

static int menu_value(struct page *p, int which)
{
    int v = value_of_menu(which);
    if (which == M_PATCH_A || which == M_PATCH_B) {
        int n = p->val[v] << 7 | p->val[v + 1];
        return n < N_PATCHES ? n : N_PATCHES - 1;
    }
    return p->val[v];
}

static void show(struct page *p, int which)
{
    menu_set(p->menu[which], 0, (double)menu_value(p, which));
}

static void send(struct page *p, int v)
{
    u8 msg[12] = { 0xB0, 99, NRPN_MSB, 0xB0, 98, (u8)v, 0xB0, 6, 0, 0xB0, 38, p->val[v] };
    send_nrpn(p->editor, msg, 1);
}

/* Slider::Listener: a menu changed */
static void page_value_changed(void *listener, void *slider)
{
    struct page *p = PAGE_OF_LISTENER(listener);
    for (int which = 0; which < N_MENUS; which++) {
        if (p->menu[which] != slider)
            continue;
        int n = (int)slider_value(slider);
        int v = value_of_menu(which);
        if (which == M_PATCH_A || which == M_PATCH_B) {
            p->val[v] = (u8)(n >> 7);
            p->val[v + 1] = (u8)(n & 0x7F);
            send(p, v);
            send(p, v + 1);
        } else {
            p->val[v] = (u8)n;
            send(p, v);
        }
        for (int i = 0; i < N_VALUES; i++)
            multi_cache[i] = p->val[i];
        multi_cache[N_VALUES] = 1;
        return;
    }
}

static void listener_nothing(void *listener)
{
    (void)listener;
}

static void page_paint(void *page, void *g)
{
    fill_all(g, find_colour(page, PANEL_COLOUR, 0));
}

/* the menus in a row, sized like the oscillator section's Core menus */
static void page_resized(void *page)
{
    struct page *p = page;
    struct rect b = local_bounds(page);
    int margin = b.w / 40;
    int cell = (b.w - 2 * margin) / N_MENUS;
    int w = cell * 4 / 5;
    int h = b.h / 4;
    for (int which = 0; which < N_MENUS; which++) {
        struct rect r = { margin + which * cell + (cell - w) / 2, b.h / 6, w, h };
        set_bounds(p->menu[which], r);
    }
}

static void make_vtables(void *component)
{
    void **stock = VT(component) - 2;       /* offset-to-top, typeinfo, then the slots */
    for (int i = 0; i < VT_SLOTS + 2; i++)
        multi_vtables[i] = stock[i];
    void **vt = page_vt();
    vt[VT_PAINT] = (void *)page_paint;
    vt[VT_RESIZED] = (void *)page_resized;
    void **lvt = listener_vt();
    lvt[-2] = 0;
    lvt[-1] = 0;
    lvt[0] = (void *)listener_nothing;
    lvt[1] = (void *)listener_nothing;
    lvt[2] = (void *)page_value_changed;
    lvt[3] = (void *)slider_drag_started;
    lvt[4] = (void *)slider_drag_ended;
}

static struct page *page_new(void *editor)
{
    struct page *p = op_new(sizeof *p);
    u8 *raw = (u8 *)p;
    for (size_t i = 0; i < sizeof *p; i++)
        raw[i] = 0;
    component_ctor(p);
    if (!multi_vtables[2])
        make_vtables(p);
    VT(p) = page_vt();
    p->listener = listener_vt();
    p->editor = editor;
    if (multi_cache[N_VALUES]) {
        for (int i = 0; i < N_VALUES; i++)
            p->val[i] = multi_cache[i];
    } else {                                 /* Iron's defaults until the synth reports */
        p->val[V_B_LO] = 1;
        p->val[V_SPLIT_NOTE] = 60;
        p->val[V_SPLIT_VELO] = 64;
    }
    for (int which = 0; which < N_MENUS; which++) {
        void *m = menu_ctor(op_new(MENU_SIZE));
        p->menu[which] = m;
        struct string s;
        string_ctor(&s, title(which));
        label_set_text(*(void **)((u8 *)m + MENU_TITLE), &s, 0);
        string_dtor(&s);
        add_and_make_visible(p, m, -1);
        int n = fill_items(m, which);
        slider_set_range(m, 0.0, (double)(n - 1), 1.0);
        slider_add_listener(m, &p->listener);
        show(p, which);
    }
    return p;
}

static void page_delete(struct page *p)
{
    for (int which = 0; which < N_MENUS; which++)
        ((void (*)(void *))VT(p->menu[which])[VT_DELETE])(p->menu[which]);
    ((void (*)(void *))VT(p)[VT_DELETE])(p);
}

void *multi_subtab_new(size_t n)
{
    u8 *t = op_new(n + 0x10);
    for (size_t i = n; i < n + 0x10; i++)
        t[i] = 0;
    return t;
}

void multi_attach(void *editor, void *subtab, int z)
{
    add_child(editor, subtab, z);
    struct page *p = page_new(editor);
    *(struct page **)((u8 *)subtab + SUBTAB_PAGE) = p;
    add_and_make_visible(subtab, p, -1);
}

void multi_subtab_resized(void *subtab)
{
    subtab_resized_stock(subtab);
    struct page *p = *(struct page **)((u8 *)subtab + SUBTAB_PAGE);
    if (p)
        set_bounds(p, local_bounds(subtab));
}

static void detach(void *subtab)
{
    struct page **slot = (struct page **)((u8 *)subtab + SUBTAB_PAGE);
    if (*slot) {
        page_delete(*slot);
        *slot = 0;
    }
}

void *multi_subtab_dtor(void *subtab)
{
    detach(subtab);
    return subtab_dtor_stock(subtab);
}

void multi_subtab_delete(void *subtab)
{
    detach(subtab);
    subtab_delete_stock(subtab);
}

/* a CC 99/98/6/38 for the Carbon editor */
void multi_midi(void *editor, void *message)
{
    const u8 *d = midi_data(message);
    if ((d[0] & 0xF0) != 0xB0)
        return;
    void *subtab = *(void **)((u8 *)editor + EDITOR_SUBTAB);
    struct page *p = subtab ? *(struct page **)((u8 *)subtab + SUBTAB_PAGE) : 0;
    if (!p)
        return;
    int cc = d[1], value = d[2] & 0x7F;
    if (cc == 99) {
        p->nrpn_msb = (u8)value;
    } else if (cc == 98) {
        p->nrpn_lsb = (u8)value;
    } else if (cc == 38 && p->nrpn_msb == NRPN_MSB && (p->nrpn_lsb <= V_ON || p->nrpn_lsb == V_ARP)) {
        int v = p->nrpn_lsb;
        p->val[v] = (u8)value;
        for (int i = 0; i < N_VALUES; i++)
            multi_cache[i] = p->val[i];
        multi_cache[N_VALUES] = 1;
        for (int which = 0; which < N_MENUS; which++) {
            int first = value_of_menu(which);
            if (v == first || ((which == M_PATCH_A || which == M_PATCH_B) && v == first + 1))
                show(p, which);
        }
    }
}
