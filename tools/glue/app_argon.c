/*
 * MODALapp 3.0 (51, arm64) glue for Iron's Argon features in the Carbon editor (see
 * modalapp_patch_macos.py, features dump-layout, argon-cores and argon-filters, and NOTES.md, "MODALapp
 * connection").
 *
 * Patch dumps (dump-layout). Iron keeps Distortion at patch +0x02 and Free Run in bit 6 of XCore's byte
 * +0x65, whose bits 4 / 5 are bit 7 of the oscillator types (types 128-135). The app's dump decoder
 * (0x100BFAA00) turns each byte into one parameter through a table: +0x02 as Free Run, +0x65 whole as
 * XCore, +0x31 / +0x32 as Cores 0-127. argon_dump hands it a copy with +0x02 = Free Run (0 / 1) and +0x65
 * = XCore alone, then sends the rest to the same listeners as NRPNs, the way Iron sends them live:
 * Distortion 36:17, and for a type above 127 36:15 / 36:16 (CC 6 = 1, CC 38 = bits 0-6) after the Core's
 * low bits. A record with +0x27 bit 4 keeps Cutoff Scaling in bit 3 of that byte: the copy has it back
 * at +0x63, with the LFO Syncs alone at +0x27. Such a record also holds Spread at +0x63 and Osc2 Tune Mode
 * in bit 5 of +0x27, sent as 36:18 and 36:19. Any other record has neither (stock patches, and an older
 * Iron's answer to the editor's state request), and they go out as 0.
 *
 * Types 96-135 (argon-cores). The Core menus list them (the name list stubs). A Core above 127 can't be
 * CC 62 / 63: argon_osc_listener sends it as NRPN 36:15 / 36:16 instead; argon_midi takes them from the
 * synth. argon_osc_graph replaces the oscillator section's waveform update (0x1009C8598): the graph's
 * Argon mode (0) draws a bank with its Wave (the Contour knob, the graph's first parameter) and WavMod
 * (Param B, 0-127 over 33 values), modes 3-6 PWM, Clocked Noise, Sine Noise and Square Noise. Where Param B
 * is a WavMod (the banks and Square Noise), a WavMod menu (the Core menus' class, 33 names) takes the
 * Param B knob's place: argon_osc_attach makes them (state at section + 0x2B0), argon_osc_graph shows
 * the menu or the knob, the menu sends Param B (the lowest value that picks its WavMod) and follows the
 * knob's value (argon_wavmod).
 *
 * Filter Types 38-45 and Distortion (argon-filters). The filter section (allocated 0x10 bytes larger,
 * extension at +0x210) gets a Distortion knob, sent and received as NRPN 36:17, and an ArgonFilterGraph
 * (the Argon editor's filter graph) over its Carbon filter graph, shown for Types 38-45 and fed with the
 * Carbon graph's own values (argon_filter_render, from the Carbon graph's renderer stub). It builds its
 * curve only with Cutoff and Reso sliders attached, so the section's Cutoff, Reso and Warp sliders are
 * attached to it; it doesn't take mouse clicks (its drag would set them without notifying, or send
 * through a sender it doesn't have), which go to the Carbon graph beneath. It strokes its curve in its
 * LookAndFeel's colour 0x21070013, which the Carbon editor's LookAndFeel doesn't set (black): its paint's
 * lookup of it goes through argon_graph_colour, which gives our graphs the Carbon graph's curve colour.
 *
 * Spread and Osc2 Tune Mode (spread, tune-mode). argon_osc_attach adds them to the oscillator section: an
 * ArgonRotaryTextSlider, the Argon editor's own Spread knob, with a number up to 63 and the interval names
 * from 64, and a menu of the Core menus' class. Both go out and come in as NRPN 36:18 / 36:19.
 * argon_mod_dests adds Iron's to the mod slots' destinations, where the panel has them: Distortion
 * (argon-filters) after Warp, Osc Spread (spread) after Osc XMod, Osc1 / Osc2 Param B (param-b-mod) after
 * Osc1 / Osc2 Contour.
 *
 * Entry points (installed by modalapp_patch_macos.py):
 *   argon_dump            replaces the patch dump decoder 0x100BFAA00 (dump_stock is its stock code)
 *   iron_tab_show         replaces Modal_Tab_Bar's 0x100E010B4 (tab_show_stock is its stock code)
 *   argon_osc_graph       replaces the oscillator section's waveform update 0x1009C8598 (osc_graph_stock)
 *   argon_osc_listener    called by the Param B listener stub for the other sliders; 1 = handled
 *   argon_osc_attach      called by the Param B constructor stub after the knobs are made
 *   argon_osc_detach      called by the Param B destructor stub
 *   argon_osc_cells       called by the Param B layout stubs: the WavMod menus' cells
 *   argon_wavmod          called by the Param B stubs when a Param B knob moves
 *   argon_midi            called by the router stub with each CC 99/98/6/38 the Carbon editor gets
 *   argon_mod_dests       replaces the mod section's build of its destination list (0x1009BBC64)
 *   argon_filter_new      replaces the filter section's operator new(0x210)
 *   argon_filter_make     replaces its constructor call (0x100981284), then adds the knob and graph
 *   argon_filter_dtor     replaces the destructor's body call (0x1009812C8)
 *   argon_filter_layout   called by the layout stubs in place of the filter section's grid layout
 *   argon_cell_*          replace the Type and Cutoff Scaling menus' grid cells
 *   argon_filter_render   called by the Carbon filter renderer stub; 1 = drawn by the Argon graph
 *   argon_graph_colour    replaces ArgonFilterGraph::paint's LookAndFeel::findColour(curve colour)
 */
#include <stdint.h>

typedef uint8_t u8;
typedef uint32_t u32;
typedef uint64_t u64;
typedef unsigned long size_t;

struct rect { int x, y, w, h; };            /* juce::Rectangle<int>, in x0/x1 */
struct pair { u64 a, b; };                  /* the grid layout's bounds argument, passed through */
struct string { void *text; };              /* juce::String */
struct midimsg { u8 raw[24]; };             /* juce::MidiMessage, returned through x8 */
struct ret24 { void *p[3]; };               /* a unique_ptr returned through x8 (declared > 16 bytes) */
struct init_list { void **items; u64 count; };   /* std::initializer_list<item *> */
struct tree { u64 w[8]; };                  /* juce::ValueTree, returned through x8 */
struct ident { void *name; };               /* juce::Identifier */
struct var { u64 w[2]; };                   /* juce::var */

/* ---- app functions (addresses in modalapp_patch_macos.py, ARGON_EXTERNS) ---- */
extern void *op_new(size_t n);
extern void op_delete(void *p);
extern void add_and_make_visible(void *parent, void *child, int z);
extern void add_child(void *parent, void *child, int z);
extern void set_bounds(void *c, struct rect r);
extern struct rect local_bounds(void *c);
extern void repaint(void *c);
extern void string_ctor(struct string *s, const char *text);
extern void string_dtor(struct string *s);
extern void label_set_text(void *label, struct string *s, int notify);
extern void slider_set_range(void *s, double lo, double hi, double step);
extern double slider_value(void *s);
extern void slider_add_listener(void *s, void *listener);
extern void slider_drag_started(void *listener, void *s);
extern void slider_drag_ended(void *listener, void *s);
extern void send_nrpn(void *editor, const u8 *msg, int when);
extern const u8 *midi_data(void *message);
extern void menu_set(void *m, int notify, double value);
extern struct ret24 make_knob(void);                /* ArgonRotarySlider, the Contour knob's class */
extern void uptr_delete(void **p);                  /* that unique_ptr's destructor */
extern void osc_labels(void *section, int osc);     /* Contour / Param B titles */
extern void set_graph(void *widget, int arg, int mode);
extern void graph_wavmod(void *graph, int wavmod);
extern struct midimsg cc_event(int channel, int cc, int value);
extern void midi_dtor(struct midimsg *m);
extern void *dev_listeners(void *p);
extern void *dev_source(void *p);
extern void dev_send(void *listeners, struct midimsg *m, void *source);
extern void *filter_make_stock(void *section, void *editor, int i, void *tree);
extern void filter_dtor_stock(void *section);
extern void grid_add(void *grid, void *comp, double row, double col, double w, double h);
extern void grid_layout(void *grid, struct pair bounds);
extern void afg_ctor(void *g, void *sender);
extern void afg_set_type(void *g, int type);
extern void afg_update(void *g);
extern void afg_attach_cutoff(void *g, void *slider);
extern void afg_attach_reso(void *g, void *slider);
extern void afg_attach_morph(void *g, void *slider);
extern void slider_remove_listener(void *s, void *listener);
extern void set_intercepts_mouse(void *c, int clicks, int child_clicks);
extern void *menu_ctor(void *m);
extern void menu_add_item(void *m, int index, struct string *s);
extern void graph_param(void *widget, double value, int notify, int slot);
extern u32 laf_find_colour(void *laf, int id);
extern struct ret24 make_text_knob(void);           /* ArgonRotaryTextSlider, the Argon editor's Spread knob */
extern void text_knob_mode(void *s, int mode);
extern void text_knob_add(void *s, int value, struct string *text);
extern void text_knob_set(void *s, int notify, double value);
extern void string_from_int(struct string *s, int value);
extern void mod_item_ctor(void *item, struct string *name, int value);
extern void mod_list_stock(void *array, struct init_list *items);
extern struct tree device_tree(void *dev);
extern void tree_dtor(struct tree *t);
extern const struct var *tree_get(struct tree *t, struct ident *id);
extern void tree_set(struct tree *t, struct ident *id, struct var *value, void *undo);
extern void ident_ctor(struct ident *id, const char *name);
extern void ident_dtor(struct ident *id);
extern u8 *laf_holder(void);                /* the app's one holder of the LookAndFeels */
extern void *top_level(void *component);
extern void send_laf_change(void *component);
extern void var_ctor(struct var *v, const char *text);
extern void var_dtor(struct var *v);
extern u8 var_is(const struct var *v, const char *text);
/* the stock code of the two hooked entry points (trampolines placed by the tool) */
extern u8 dump_stock(void *dev, const u8 *msg, int flag);
extern void osc_graph_stock(void *section, int osc, int core);
extern void tab_show_stock(void *bar);

/* ---- placed by the tool ---- */
extern const u8 argon_flags[];              /* in the glue segment: the features built */
extern const char iron_name[];              /* the name a synth running Iron goes by (feature iron-name) */
extern u8 argon_globals[];                  /* zero-filled end of __DATA */

#define F_CORES   1
#define F_FILTERS 2
#define F_DUMPS   4
#define F_SPREAD  8
#define F_PARAM_B 128
#define F_TUNE    16
#define F_NAME    32
#define F_COLOUR  64

/* oscillator section (editor + 0x280) */
#define EDITOR_OSC     0x280
#define OSC_SENDER     0x168
#define OSC_WIDGETS    0x188                /* unique_ptr: the Contour knob with the waveform graph */
#define OSC_MENUS      0x1E8                /* unique_ptr: the Core menus */
#define OSC_KNOBS      0x298                /* unique_ptr: the Param B knobs (feature param-b) */
#define OSC_EXT        0x2B0                /* struct oext * (the Param B allocation stub zeroes it) */
#define WIDGET_GRAPH   0x1C8
#define GRAPH_MODE     0x537C
/* filter section (editor + 0x288) */
#define EDITOR_FILTER  0x288
#define FILTER_PLOTTER 0x1A0
#define FILTER_KNOBS   0x1A8                /* unique_ptr: Cutoff, Reso, Warp (Slider at +0x18) */
#define FILTER_EXT     0x210                /* struct fext * (the stock size) */
/* knobs (ArgonRotarySlider) */
#define KNOB_SLIDER    0x18
#define KNOB_TITLE     0x1D0
#define KNOB_SET_VALUE 18                   /* vtable slot: setValue(d0, notification) */
/* juce::Component vtable */
#define VT_DELETE      1
#define VT_SET_VISIBLE 12
/* ArgonFilterGraph */
#define AFG_SIZE       0x250
#define AFG_CUTOFF     0x210
#define AFG_RESO       0x214
#define AFG_MORPH      0x218
#define AFG_LISTENER   0xF8
#define AFG_SLIDERS    0x1E8                /* Cutoff, Reso, Morph slider pointers */
#define CARBON_CURVE   0x21070036           /* the Carbon filter graph's curve colour */
/* menus (ArgonTextSlider, the Core menus' class) */
#define MENU_SIZE      0x2B0
#define MENU_TITLE     0x1C0
/* the LookAndFeels: every Carbon section uses one of these two, in the holder */
#define HOLDER_CARBON  0x9C8
#define HOLDER_CARBON2 0xBB8
#define LAF_COLOURS    0xE8                 /* juce::Array of {colour ID, ARGB}, sorted by ID */
/* Modal_Tab_Bar and its tabs */
#define BAR_TAB        0x1D0                /* the tab on show */
#define TAB_TREE       0x470                /* its device's tree */
/* the mod section's destinations: {String name, int value}, value = the firmware's destination + 1 */
#define MOD_ITEM_SIZE  0x10
#define MOD_ITEM_VALUE 8

enum { FIRST_ARGON = 96, FIRST_X2 = 132, LAST_TYPE = 135, GRAPH_ARGON = 0, GRAPH_PWM = 3 };
enum { FIRST_ARGON_FILTER = 38, N_ARGON_FILTERS = 8 };
enum { NRPN_MSB = 36, NRPN_TYPE1 = 15, NRPN_DIST = 17, NRPN_SPREAD = 18, NRPN_TUNE = 19 };
enum { MAX_SECTIONS = 4, N_WAVMODS = 33 };
enum { SPREAD_MAX = 127, SPREAD_FIRST_INTERVAL = 64, SPREAD_STEP = 8, N_SPREAD_INTERVALS = 8 };
enum { N_MOD_DESTS = 59, MOD_ITEM_CONTOUR1 = 1, MOD_ITEM_CONTOUR2 = 2, MOD_ITEM_XMOD = 3, MOD_ITEM_WARP = 22,
       MOD_ITEM_DIST = 60, MOD_ITEM_SPREAD = 61, MOD_ITEM_PARAM_B1 = 62, MOD_ITEM_PARAM_B2 = 63 };

static const char wavmod_names[N_WAVMODS][13] = {     /* Argon's, as Iron's panel shows them */
    "Off", "Derez 1", "Derez 2", "Derez 3", "Crush 1", "Crush 2", "Resample 1", "Resample 2", "Resample 3",
    "Simplify 1", "Simplify 2", "Dual Rect 1", "Dual Rect 2", "Tri Fold", "Sine Fold", "Shaper 1", "Shaper 2",
    "Shaper 3", "Cubic PS", "Scrunch PS", "SineReadPS", "Ror PS", "Rubber", "WinAmpSyn", "Reso Sync", "HalfRect",
    "HalfRectInv", "Shaped RM", "Symm Signs", "Mirror", "Half Rev", "Digital Wrap", "Sign Sub",
};

static const char spread_intervals[N_SPREAD_INTERVALS][8] = {   /* as Iron's panel shows them */
    "Maj 3rd", "4th", "5th", "Oct", "Oct 5th", "5th-", "Oct-", "Oct--",
};

struct oext {
    void *listener;                         /* juce::Slider::Listener: its vtable pointer (first) */
    void *section;
    void *menu[2];
    void *spread, *tune_mode;
};

struct fext {
    void *listener;                         /* juce::Slider::Listener: its vtable pointer (first) */
    void *section, *editor, *knob, *graph;
};

struct globals {
    void *listener_vt[7];                   /* offset-to-top, typeinfo, then the Listener's 5 slots */
    void *menu_vt[7];                       /* the same for the WavMod menus' listener */
    struct fext *fx[MAX_SECTIONS];          /* live filter sections, for the renderer stub */
    u8 nrpn_msb, nrpn_lsb;
    u8 rusty;                               /* the Carbon LookAndFeels have Iron's colours */
    void *tab_bar;
};

#define G ((struct globals *)argon_globals)
#define VT(obj) (*(void ***)(obj))
#define AT(p, off) (*(void **)((u8 *)(p) + (off)))

static int on(int f) { return argon_flags[0] & f; }

static void knob_set(void *knob, int value)
{
    ((void (*)(void *, double, int))VT(knob)[KNOB_SET_VALUE])(knob, (double)value, 0);
}

static void send_nrpn_value(void *editor, int lsb, int data_msb, int value)
{
    u8 msg[12] = { 0xB0, 99, NRPN_MSB, 0xB0, 98, (u8)lsb, 0xB0, 6, (u8)data_msb, 0xB0, 38, (u8)(value & 0x7F) };
    send_nrpn(editor, msg, 1);
}

/* ---- patch dumps ---- */

static void dev_cc(void *dev, int cc, int value)
{
    struct midimsg m = cc_event(1, cc, value);
    dev_send(dev_listeners((u8 *)dev + 0xB8), &m, dev_source((u8 *)dev + 0x68));
    midi_dtor(&m);
}

static void dev_nrpn(void *dev, int lsb, int data_msb, int value)
{
    dev_cc(dev, 99, NRPN_MSB);
    dev_cc(dev, 98, lsb);
    dev_cc(dev, 6, data_msb);
    dev_cc(dev, 38, value & 0x7F);
}

static void tree_put(struct tree *t, struct ident *id, const char *text)
{
    struct var v;
    var_ctor(&v, text);
    tree_set(t, id, &v, 0);
    var_dtor(&v);
}

/* Iron's colours, in place of the Carbon LookAndFeels' greys. Every Carbon-based synth shares those two
   LookAndFeels, so the colours go with the tab on show. Nothing else in them has these values, and no two
   pairs share one, so a swap can be undone. The dark panels stay as they are: their menus keep the fill
   they were built with. The dark tones are darker than the greys' share of the panel would give, so that
   labels stand out from the rust as much as they do from the grey. */
static const u32 iron_colours[][2] = {
    { 0xFF888888, 0xFF9A5230 },             /* the panels */
    { 0xFF7A7A7A, 0xFF8A4A2B },
    { 0xFF747474, 0xFF834629 },             /* the tab that's selected */
    { 0xFF626262, 0xFF6F3B23 },
    { 0xFF505050, 0xFF381A0F },             /* labels, lines and knob rings */
    { 0xFF3B3B3B, 0xFF2C140C },
};

static void swap_colours(u8 *laf, int rusty)
{
    struct { u32 id, argb; } *set = AT(laf, LAF_COLOURS);
    int count = *(int *)(laf + LAF_COLOURS + 12);
    for (int i = 0; i < count; i++)
        for (unsigned c = 0; c < sizeof iron_colours / sizeof iron_colours[0]; c++)
            if (set[i].argb == iron_colours[c][!rusty]) {
                set[i].argb = iron_colours[c][rusty];
                break;
            }
}

static void show_tab_colours(void)
{
    void *bar = G->tab_bar;
    if (!bar)
        return;
    u8 *tab = AT(bar, BAR_TAB);
    int rusty = 0;
    if (tab) {
        struct ident name;
        ident_ctor(&name, "Name");
        rusty = var_is(tree_get((struct tree *)(tab + TAB_TREE), &name), iron_name) != 0;
        ident_dtor(&name);
    }
    if (rusty == G->rusty)
        return;
    G->rusty = rusty;
    u8 *holder = laf_holder();
    swap_colours(holder + HOLDER_CARBON, rusty);
    swap_colours(holder + HOLDER_CARBON2, rusty);
    send_laf_change(top_level(bar));
}

/* replaces Modal_Tab_Bar's 0x100E010B4, which it calls whenever the tab on show or the tabs change */
void iron_tab_show(void *bar)
{
    tab_show_stock(bar);
    G->tab_bar = bar;
    show_tab_colours();
}

/* The layout bit is Iron's alone, so a dump that has it names the synth. The device tree's Name and Suffix
   are what the app shows, and Suffix already holds the unit's letter (M, X or none, from its variant). The
   tab only rebuilds its title when Suffix changes: hence the value in between. */
static void show_iron(void *dev)
{
    struct tree t = device_tree(dev);
    struct ident name, suffix;
    ident_ctor(&name, "Name");
    ident_ctor(&suffix, "Suffix");
    if (!var_is(tree_get(&t, &name), iron_name)) {
        const struct var *now = tree_get(&t, &suffix);
        const char *letter = var_is(now, "M") ? "M" : var_is(now, "X") ? "X" : "";
        tree_put(&t, &name, iron_name);
        tree_put(&t, &suffix, " ");
        tree_put(&t, &suffix, letter);
    }
    ident_dtor(&suffix);
    ident_dtor(&name);
    tree_dtor(&t);
    if (on(F_COLOUR))
        show_tab_colours();
}

u8 argon_dump(void **devp, const u8 *msg, int flag)
{
    if (msg[5] != 2)
        return dump_stock(devp, msg, flag);
    u8 copy[137];
    for (int i = 0; i < 137; i++)
        copy[i] = msg[i];
    const u8 *r = msg + 8;
    copy[8 + 0x02] = r[0x65] & 0x40 ? 1 : 0;   /* the stock table's ID there is Free Run */
    copy[8 + 0x65] = r[0x65] & 0x0F;           /* XCore */
    if (r[0x27] & 0x10) {                      /* Iron's layout: Cutoff Scaling is bit 3 of the LFO Syncs' byte */
        copy[8 + 0x27] = r[0x27] & 0x07;
        copy[8 + 0x63] = r[0x27] >> 3 & 1;     /* the stock table's ID there is Cutoff Scaling */
    }
    int layout = r[0x27] & 0x10;
    u8 ret = dump_stock(devp, copy, flag);
    void *dev = *devp;
    if (on(F_NAME) && layout)
        show_iron(dev);
    if (on(F_FILTERS))
        dev_nrpn(dev, NRPN_DIST, 0, r[0x02]);
    if (on(F_SPREAD))
        dev_nrpn(dev, NRPN_SPREAD, 0, layout ? r[0x63] : 0);
    if (on(F_TUNE))
        dev_nrpn(dev, NRPN_TUNE, 0, layout ? r[0x27] >> 5 & 1 : 0);
    if (on(F_CORES))
        for (int osc = 0; osc < 2; osc++)
            if (r[0x65] & 0x10 << osc)
                dev_nrpn(dev, NRPN_TYPE1 + osc, 1, r[0x31 + osc]);
    return ret;
}

/* ---- oscillator types 96-135 ---- */

static void listener_nothing(void *listener)
{
    (void)listener;
}

static void **make_listener_vt(void **vt, void *changed)
{
    if (!vt[2]) {
        vt[0] = 0;
        vt[1] = 0;
        vt[2] = (void *)listener_nothing;
        vt[3] = (void *)listener_nothing;
        vt[4] = changed;
        vt[5] = (void *)slider_drag_started;
        vt[6] = (void *)slider_drag_ended;
    }
    return vt + 2;
}

static void *osc_graph(void *section, int osc)
{
    void *widget = AT(section, OSC_WIDGETS + 8 * osc);
    return widget ? AT(widget, WIDGET_GRAPH) : 0;
}

static int wavmod(int param_b)
{
    return (param_b & 0x7F) * 33 >> 7;
}

static int has_wavmod(int core)
{
    return (core >= FIRST_ARGON && core < FIRST_X2) || core == LAST_TYPE;
}

static void set_visible(void *c, int visible)
{
    ((void (*)(void *, int))VT(c)[VT_SET_VISIBLE])(c, visible);
}

/* the WavMod menu where Param B is a WavMod, the Param B knob elsewhere */
static void show_wavmod(void *section, int osc, int core)
{
    struct oext *x = AT(section, OSC_EXT);
    void *knob = AT(section, OSC_KNOBS + 8 * osc);
    if (!x || !x->menu[osc] || !knob)
        return;
    int menu = has_wavmod(core);
    set_visible((u8 *)knob + KNOB_SLIDER, !menu);
    set_visible(x->menu[osc], menu);
}

void argon_osc_graph(void *section, int osc, int core)
{
    if (on(F_CORES))
        show_wavmod(section, osc, core);
    if (!on(F_CORES) || core < FIRST_ARGON) {
        osc_graph_stock(section, osc, core);
        return;
    }
    void *widget = AT(section, OSC_WIDGETS + 8 * osc);
    if (core < FIRST_X2) {
        set_graph(widget, core - FIRST_ARGON, GRAPH_ARGON);
        void *knob = AT(section, OSC_KNOBS + 8 * osc);
        void *g = AT(widget, WIDGET_GRAPH);
        if (g)
            graph_wavmod(g, wavmod(knob ? (int)slider_value((u8 *)knob + KNOB_SLIDER) : 0));
    } else {
        set_graph(widget, 0, GRAPH_PWM + (core > LAST_TYPE ? LAST_TYPE : core) - FIRST_X2);
    }
}

void argon_wavmod(void *section, int osc, int value)
{
    if (!on(F_CORES))
        return;
    void *g = osc_graph(section, osc);
    if (g && *(int *)((u8 *)g + GRAPH_MODE) == GRAPH_ARGON)
        graph_wavmod(g, wavmod(value));
    struct oext *x = AT(section, OSC_EXT);
    if (x && x->menu[osc])
        menu_set(x->menu[osc], 0, (double)wavmod(value));
}

/* Spread or Tune Mode changed, or a WavMod menu: Param B = the lowest value that picks that WavMod (Iron:
 * value * 33 >> 7) */
static void osc_control_changed(void *listener, void *slider)
{
    struct oext *x = listener;
    if (slider == x->spread || slider == x->tune_mode) {
        send_nrpn_value(AT(x->section, OSC_SENDER), slider == x->spread ? NRPN_SPREAD : NRPN_TUNE, 0,
                        (int)slider_value(slider));
        return;
    }
    for (int osc = 0; osc < 2; osc++) {
        if (slider != x->menu[osc])
            continue;
        int w = (int)slider_value(slider);
        int value = (w * 128 + N_WAVMODS - 1) / N_WAVMODS;
        void *section = x->section;
        void *knob = AT(section, OSC_KNOBS + 8 * osc);
        if (knob)
            knob_set(knob, value);
        send_nrpn_value(AT(section, OSC_SENDER), 13 + osc, 0, value);
        void *widget = AT(section, OSC_WIDGETS + 8 * osc);
        if (widget)
            graph_param(widget, (double)value, 0, 1);
        void *g = osc_graph(section, osc);
        if (g && *(int *)((u8 *)g + GRAPH_MODE) == GRAPH_ARGON)
            graph_wavmod(g, w);
    }
}

int argon_osc_listener(void *section, void *slider)
{
    if (!on(F_CORES))
        return 0;
    for (int osc = 0; osc < 2; osc++) {
        if (slider != AT(section, OSC_MENUS + 8 * osc))
            continue;
        int core = (int)slider_value(slider);
        if (core < 128)
            return 0;                           /* CC 62 / 63, as before */
        send_nrpn_value(AT(section, OSC_SENDER), NRPN_TYPE1 + osc, 1, core);
        osc_labels(section, osc);
        argon_osc_graph(section, osc, core);
        return 1;
    }
    return 0;
}

static void set_title(void *label, const char *text)
{
    struct string s;
    string_ctor(&s, text);
    label_set_text(label, &s, 0);
    string_dtor(&s);
}

static void text_knob_name(void *knob, int value, const char *name)
{
    struct string s;
    string_ctor(&s, name);
    text_knob_add(knob, value, &s);
    string_dtor(&s);
}

/* the Argon editor's Spread knob, set up as that editor does (0x1006E9F74) */
static void *make_spread(void *section, struct oext *x)
{
    void *k = make_text_knob().p[0];
    if (!k)
        return 0;
    add_and_make_visible(section, k, -1);
    set_title(AT(k, MENU_TITLE), "Spread");
    slider_set_range(k, 0.0, (double)SPREAD_MAX, 1.0);
    text_knob_mode(k, 1);
    for (int v = 0; v < SPREAD_FIRST_INTERVAL; v++) {
        struct string s;
        string_from_int(&s, v);
        text_knob_add(k, v, &s);
        string_dtor(&s);
    }
    for (int v = SPREAD_FIRST_INTERVAL; v <= SPREAD_MAX; v++)
        text_knob_name(k, v, spread_intervals[(v - SPREAD_FIRST_INTERVAL) / SPREAD_STEP]);
    slider_add_listener(k, &x->listener);
    text_knob_set(k, 0, 0.0);
    return k;
}

static void *make_tune_mode(void *section, struct oext *x)
{
    static const char names[2][10] = { "Semitones", "Ratios" };
    void *m = menu_ctor(op_new(MENU_SIZE));
    set_title(AT(m, MENU_TITLE), "Tune Mode");
    for (int i = 0; i < 2; i++) {
        struct string s;
        string_ctor(&s, names[i]);
        menu_add_item(m, i, &s);
        string_dtor(&s);
    }
    slider_set_range(m, 0.0, 1.0, 1.0);
    add_and_make_visible(section, m, -1);
    slider_add_listener(m, &x->listener);
    menu_set(m, 0, 0.0);
    return m;
}

void argon_osc_attach(void *section)
{
    if (!on(F_CORES))
        return;
    struct oext *x = op_new(sizeof *x);
    x->listener = make_listener_vt(G->menu_vt, (void *)osc_control_changed);
    x->section = section;
    x->spread = on(F_SPREAD) ? make_spread(section, x) : 0;
    x->tune_mode = on(F_TUNE) ? make_tune_mode(section, x) : 0;
    for (int osc = 0; osc < 2; osc++) {
        void *m = menu_ctor(op_new(MENU_SIZE));
        x->menu[osc] = m;
        set_title(AT(m, MENU_TITLE), osc ? "WavMod 2" : "WavMod 1");
        for (int i = 0; i < N_WAVMODS; i++) {
            struct string s;
            string_ctor(&s, wavmod_names[i]);
            menu_add_item(m, i, &s);
            string_dtor(&s);
        }
        slider_set_range(m, 0.0, (double)(N_WAVMODS - 1), 1.0);
        add_child(section, m, -1);
        slider_add_listener(m, &x->listener);
    }
    AT(section, OSC_EXT) = x;
}

void argon_osc_detach(void *section)
{
    struct oext *x = AT(section, OSC_EXT);
    if (!x)
        return;
    for (int osc = 0; osc < 2; osc++)
        if (x->menu[osc])
            ((void (*)(void *))VT(x->menu[osc])[VT_DELETE])(x->menu[osc]);
    if (x->spread)
        ((void (*)(void *))VT(x->spread)[VT_DELETE])(x->spread);
    if (x->tune_mode)
        ((void (*)(void *))VT(x->tune_mode)[VT_DELETE])(x->tune_mode);
    op_delete(x);
    AT(section, OSC_EXT) = 0;
}

/* WavMod menus: in the Param B knobs' place (desktop: the Core menus' height, centred on the knob). Spread:
 * above XMod, where the tool moves the Free button from on the desktop. Tune Mode: on Osc2's side, above its
 * Param B knob on the desktop and below it on small screens. Grids as for the filter section's, below */
void argon_osc_cells(void *grid, void *section, int desktop)
{
    struct oext *x = AT(section, OSC_EXT);
    if (!x)
        return;
    for (int osc = 0; osc < 2; osc++) {
        if (!x->menu[osc])
            continue;
        if (desktop)
            grid_add(grid, x->menu[osc], 17.0, osc ? 32.0 : 0.0, 8.0, 12.0);
        else
            grid_add(grid, x->menu[osc], 9.0, osc ? 18.0 : 8.0, 4.0, 6.0);
    }
    if (x->spread) {
        if (desktop)
            grid_add(grid, x->spread, 1.0, 16.0, 8.0, 17.0);
        else
            grid_add(grid, x->spread, 7.0, 13.0, 4.0, 6.0);
    }
    if (x->tune_mode) {
        if (desktop)
            grid_add(grid, x->tune_mode, 2.0, 32.0, 8.0, 12.0);
        else
            grid_add(grid, x->tune_mode, 15.0, 18.0, 4.0, 4.0);
    }
}

/* ---- mod destinations ---- */

/* the list owns its items, so ours are new ones like them */
static void *mod_item(const char *name, int value)
{
    struct string s;
    string_ctor(&s, name);
    void *item = op_new(MOD_ITEM_SIZE);
    mod_item_ctor(item, &s, value);
    string_dtor(&s);
    return item;
}

/* the stock list with Distortion after Warp, Osc Spread after Osc XMod and Param B after each Contour */
void argon_mod_dests(void *array, struct init_list *in)
{
    void *items[N_MOD_DESTS + 4];
    struct init_list out = { items, 0 };
    for (u64 i = 0; i < in->count && i < N_MOD_DESTS; i++) {
        int value = *(int *)((u8 *)in->items[i] + MOD_ITEM_VALUE);
        items[out.count++] = in->items[i];
        if (on(F_FILTERS) && value == MOD_ITEM_WARP)
            items[out.count++] = mod_item("Distortion", MOD_ITEM_DIST);
        if (on(F_SPREAD) && value == MOD_ITEM_XMOD)
            items[out.count++] = mod_item("Osc Spread", MOD_ITEM_SPREAD);
        if (on(F_PARAM_B) && value == MOD_ITEM_CONTOUR1)
            items[out.count++] = mod_item("Osc1 Param B", MOD_ITEM_PARAM_B1);
        if (on(F_PARAM_B) && value == MOD_ITEM_CONTOUR2)
            items[out.count++] = mod_item("Osc2 Param B", MOD_ITEM_PARAM_B2);
    }
    mod_list_stock(array, &out);
}

/* ---- filter section: Distortion knob and Argon filter graph ---- */

static void knob_changed(void *listener, void *slider)
{
    struct fext *x = listener;
    if (x->knob && slider == (u8 *)x->knob + KNOB_SLIDER)
        send_nrpn_value(x->editor, NRPN_DIST, 0, (int)slider_value(slider));
}


void *argon_filter_new(size_t n)
{
    u8 *s = op_new(n + 0x10);
    for (size_t i = n; i < n + 0x10; i++)
        s[i] = 0;
    return s;
}

void *argon_filter_make(void *section, void *editor, int i, void *tree)
{
    void *ret = filter_make_stock(section, editor, i, tree);
    if (!on(F_FILTERS))
        return ret;
    struct fext *x = op_new(sizeof *x);
    x->listener = make_listener_vt(G->listener_vt, (void *)knob_changed);
    x->section = section;
    x->editor = editor;
    x->knob = make_knob().p[0];
    x->graph = 0;
    AT(section, FILTER_EXT) = x;
    if (x->knob) {
        void *s = (u8 *)x->knob + KNOB_SLIDER;
        add_and_make_visible(section, s, -1);
        slider_set_range(s, 0.0, 127.0, 1.0);
        knob_set(x->knob, 0);
        slider_add_listener(s, &x->listener);
        set_title(AT(x->knob, KNOB_TITLE), "Distortion");
    }
    void *plotter = AT(section, FILTER_PLOTTER);
    if (plotter) {
        void *g = op_new(AFG_SIZE);
        afg_ctor(g, 0);
        void *knob[3];
        for (int k = 0; k < 3; k++)
            knob[k] = AT(section, FILTER_KNOBS + 8 * k);
        if (knob[0] && knob[1] && knob[2]) {          /* it draws nothing without them */
            afg_attach_cutoff(g, (u8 *)knob[0] + KNOB_SLIDER);
            afg_attach_reso(g, (u8 *)knob[1] + KNOB_SLIDER);
            afg_attach_morph(g, (u8 *)knob[2] + KNOB_SLIDER);
        }
        set_intercepts_mouse(g, 0, 0);
        add_child(plotter, g, -1);
        x->graph = g;
    }
    for (int k = 0; k < MAX_SECTIONS; k++)
        if (!G->fx[k]) {
            G->fx[k] = x;
            break;
        }
    return ret;
}

void argon_filter_dtor(void *section)
{
    struct fext *x = AT(section, FILTER_EXT);
    if (x) {
        for (int k = 0; k < MAX_SECTIONS; k++)
            if (G->fx[k] == x)
                G->fx[k] = 0;
        if (x->graph) {                               /* its destructor doesn't stop listening */
            for (int k = 0; k < 3; k++) {
                void *s = AT(x->graph, AFG_SLIDERS + 8 * k);
                if (s)
                    slider_remove_listener(s, (u8 *)x->graph + AFG_LISTENER);
            }
            ((void (*)(void *))VT(x->graph)[VT_DELETE])(x->graph);
        }
        if (x->knob)
            uptr_delete(&x->knob);
        op_delete(x);
        AT(section, FILTER_EXT) = 0;
    }
    filter_dtor_stock(section);
}

/* the knob beside Cutoff; the Type and Cutoff Scaling menus share the row under the graph
 * (grids: small screens 36 rows x 16 columns, desktop 72 x 40; cells are row, column, width, height) */
void argon_filter_layout(void *grid, struct pair bounds, void *section, int desktop)
{
    struct fext *x = AT(section, FILTER_EXT);
    if (x && x->knob) {
        void *s = (u8 *)x->knob + KNOB_SLIDER;
        if (desktop)
            grid_add(grid, s, 33.0, 20.0, 20.0, 18.0);
        else
            grid_add(grid, s, 17.0, 8.0, 7.0, 9.0);
    }
    grid_layout(grid, bounds);
    void *plotter = AT(section, FILTER_PLOTTER);
    if (x && x->graph && plotter)
        set_bounds(x->graph, local_bounds(plotter));
}

void argon_cell_type_small(void *grid, void *c, double r, double col, double w, double h)
{
    (void)r, (void)col, (void)w, (void)h;
    grid_add(grid, c, 12.0, 1.0, 8.0, 4.0);
}

void argon_cell_scaling_small(void *grid, void *c, double r, double col, double w, double h)
{
    (void)r, (void)col, (void)w, (void)h;
    grid_add(grid, c, 12.0, 10.5, 4.0, 4.0);
}

void argon_cell_type_desktop(void *grid, void *c, double r, double col, double w, double h)
{
    (void)r, (void)col, (void)w, (void)h;
    grid_add(grid, c, 22.0, 2.0, 22.0, 12.0);
}

void argon_cell_scaling_desktop(void *grid, void *c, double r, double col, double w, double h)
{
    (void)r, (void)col, (void)w, (void)h;
    grid_add(grid, c, 22.0, 26.0, 12.0, 12.0);
}

int argon_filter_render(void *plotter, int type, int cutoff, int reso, int warp)
{
    struct fext *x = 0;
    for (int k = 0; k < MAX_SECTIONS && !x; k++)
        if (G->fx[k] && AT(G->fx[k]->section, FILTER_PLOTTER) == plotter)
            x = G->fx[k];
    if (!x || !x->graph)
        return 0;
    void *g = x->graph;
    if (type < FIRST_ARGON_FILTER) {
        set_visible(g, 0);
        return 0;
    }
    int t = type - FIRST_ARGON_FILTER;
    *(int *)((u8 *)g + AFG_CUTOFF) = cutoff & 0x7F;
    *(int *)((u8 *)g + AFG_RESO) = reso & 0x7F;
    *(int *)((u8 *)g + AFG_MORPH) = warp & 0x7F;
    afg_set_type(g, t < N_ARGON_FILTERS ? t : N_ARGON_FILTERS - 1);
    afg_update(g);
    set_visible(g, 1);
    repaint(g);
    return 1;
}

/* the Argon graph's curve colour: Carbon's on our graphs, the stock lookup on the Argon editor's */
u32 argon_graph_colour(void *laf, int id, void *graph)
{
    for (int k = 0; k < MAX_SECTIONS; k++)
        if (G->fx[k] && G->fx[k]->graph == graph)
            return laf_find_colour(laf, CARBON_CURVE);
    return laf_find_colour(laf, id);
}

/* ---- MIDI from the synth: a CC 99/98/6/38 for the Carbon editor ---- */

void argon_midi(void *editor, void *message)
{
    const u8 *d = midi_data(message);
    if ((d[0] & 0xF0) != 0xB0)
        return;
    int cc = d[1], value = d[2] & 0x7F;
    if (cc == 99) {
        G->nrpn_msb = (u8)value;
        return;
    }
    if (cc == 98) {
        G->nrpn_lsb = (u8)value;
        return;
    }
    if (cc != 38 || G->nrpn_msb != NRPN_MSB)
        return;
    int lsb = G->nrpn_lsb;
    if (on(F_CORES) && (lsb == NRPN_TYPE1 || lsb == NRPN_TYPE1 + 1)) {
        /* Iron sends 36:15 / 36:16 only for a type above 127: CC 38 is its low 7 bits */
        int osc = lsb - NRPN_TYPE1;
        void *s = AT(editor, EDITOR_OSC);
        void *menu = s ? AT(s, OSC_MENUS + 8 * osc) : 0;
        if (!menu)
            return;
        menu_set(menu, 0, (double)(128 + value));
        argon_osc_graph(s, osc, (int)slider_value(menu));
        osc_labels(s, osc);
    } else if (on(F_FILTERS) && lsb == NRPN_DIST) {
        void *s = AT(editor, EDITOR_FILTER);
        struct fext *x = s ? AT(s, FILTER_EXT) : 0;
        if (x && x->knob)
            knob_set(x->knob, value);
    } else if (lsb == NRPN_SPREAD || lsb == NRPN_TUNE) {
        void *s = AT(editor, EDITOR_OSC);
        struct oext *x = s ? AT(s, OSC_EXT) : 0;
        if (x && lsb == NRPN_SPREAD && x->spread)
            text_knob_set(x->spread, 0, (double)value);
        else if (x && lsb == NRPN_TUNE && x->tune_mode)
            menu_set(x->tune_mode, 0, value ? 1.0 : 0.0);
    }
}
