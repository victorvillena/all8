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
 * low bits.
 *
 * Types 96-135 (argon-cores). The Core menus list them (the name list stubs). A Core above 127 can't be
 * CC 62 / 63: argon_osc_listener sends it as NRPN 36:15 / 36:16 instead; argon_midi takes them from the
 * synth. argon_osc_graph replaces the oscillator section's waveform update (0x1009C8598): the graph's
 * Argon mode (0) draws a bank with its Wave (the Contour knob, the graph's first parameter) and WavMod
 * (Param B, 0-127 over 33 values), modes 3-6 PWM, Clocked Noise, Sine Noise and Square Noise.
 *
 * Filter Types 38-45 and Distortion (argon-filters). The filter section (allocated 0x10 bytes larger,
 * extension at +0x210) gets a Distortion knob, sent and received as NRPN 36:17, and an ArgonFilterGraph
 * (the Argon editor's filter graph) over its Carbon filter graph, shown for Types 38-45 and fed with the
 * Carbon graph's own values (argon_filter_render, from the Carbon graph's renderer stub). No sliders are
 * attached to it, so dragging on it does nothing (its drag code checks them).
 *
 * Entry points (installed by modalapp_patch_macos.py):
 *   argon_dump            replaces the patch dump decoder 0x100BFAA00 (dump_stock is its stock code)
 *   argon_osc_graph       replaces the oscillator section's waveform update 0x1009C8598 (osc_graph_stock)
 *   argon_osc_listener    called by the Param B listener stub for the other sliders; 1 = handled
 *   argon_wavmod          called by the Param B stubs when a Param B knob moves
 *   argon_midi            called by the router stub with each CC 99/98/6/38 the Carbon editor gets
 *   argon_filter_new      replaces the filter section's operator new(0x210)
 *   argon_filter_make     replaces its constructor call (0x100981284), then adds the knob and graph
 *   argon_filter_dtor     replaces the destructor's body call (0x1009812C8)
 *   argon_filter_layout   called by the layout stubs in place of the filter section's grid layout
 *   argon_cell_*          replace the Type and Cutoff Scaling menus' grid cells
 *   argon_filter_render   called by the Carbon filter renderer stub; 1 = drawn by the Argon graph
 */
#include <stdint.h>

typedef uint8_t u8;
typedef uint64_t u64;
typedef unsigned long size_t;

struct rect { int x, y, w, h; };            /* juce::Rectangle<int>, in x0/x1 */
struct pair { u64 a, b; };                  /* the grid layout's bounds argument, passed through */
struct string { void *text; };              /* juce::String */
struct midimsg { u8 raw[24]; };             /* juce::MidiMessage, returned through x8 */
struct ret24 { void *p[3]; };               /* a unique_ptr returned through x8 (declared > 16 bytes) */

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
/* the stock code of the two hooked entry points (trampolines placed by the tool) */
extern u8 dump_stock(void *dev, const u8 *msg, int flag);
extern void osc_graph_stock(void *section, int osc, int core);

/* ---- placed by the tool ---- */
extern const u8 argon_flags[];              /* in the glue segment: the features built */
extern u8 argon_globals[];                  /* zero-filled end of __DATA */

#define F_CORES   1
#define F_FILTERS 2
#define F_DUMPS   4

/* oscillator section (editor + 0x280) */
#define EDITOR_OSC     0x280
#define OSC_SENDER     0x168
#define OSC_WIDGETS    0x188                /* unique_ptr: the Contour knob with the waveform graph */
#define OSC_MENUS      0x1E8                /* unique_ptr: the Core menus */
#define OSC_KNOBS      0x298                /* unique_ptr: the Param B knobs (feature param-b) */
#define WIDGET_GRAPH   0x1C8
#define GRAPH_MODE     0x537C
/* filter section (editor + 0x288) */
#define EDITOR_FILTER  0x288
#define FILTER_PLOTTER 0x1A0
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

enum { FIRST_ARGON = 96, FIRST_X2 = 132, LAST_TYPE = 135, GRAPH_ARGON = 0, GRAPH_PWM = 3 };
enum { FIRST_ARGON_FILTER = 38, N_ARGON_FILTERS = 8 };
enum { NRPN_MSB = 36, NRPN_TYPE1 = 15, NRPN_DIST = 17 };
enum { MAX_SECTIONS = 4 };

struct fext {
    void *listener;                         /* juce::Slider::Listener: its vtable pointer (first) */
    void *section, *editor, *knob, *graph;
};

struct globals {
    void *listener_vt[7];                   /* offset-to-top, typeinfo, then the Listener's 5 slots */
    struct fext *fx[MAX_SECTIONS];          /* live filter sections, for the renderer stub */
    u8 nrpn_msb, nrpn_lsb;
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
    u8 ret = dump_stock(devp, copy, flag);
    void *dev = *devp;
    if (on(F_FILTERS))
        dev_nrpn(dev, NRPN_DIST, 0, r[0x02]);
    if (on(F_CORES))
        for (int osc = 0; osc < 2; osc++)
            if (r[0x65] & 0x10 << osc)
                dev_nrpn(dev, NRPN_TYPE1 + osc, 1, r[0x31 + osc]);
    return ret;
}

/* ---- oscillator types 96-135 ---- */

static void *osc_graph(void *section, int osc)
{
    void *widget = AT(section, OSC_WIDGETS + 8 * osc);
    return widget ? AT(widget, WIDGET_GRAPH) : 0;
}

static int wavmod(int param_b)
{
    return (param_b & 0x7F) * 33 >> 7;
}

void argon_osc_graph(void *section, int osc, int core)
{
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
    void *g = osc_graph(section, osc);
    if (on(F_CORES) && g && *(int *)((u8 *)g + GRAPH_MODE) == GRAPH_ARGON)
        graph_wavmod(g, wavmod(value));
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

/* ---- filter section: Distortion knob and Argon filter graph ---- */

static void listener_nothing(void *listener)
{
    (void)listener;
}

static void knob_changed(void *listener, void *slider)
{
    struct fext *x = listener;
    if (x->knob && slider == (u8 *)x->knob + KNOB_SLIDER)
        send_nrpn_value(x->editor, NRPN_DIST, 0, (int)slider_value(slider));
}

static void **listener_vt(void)
{
    void **vt = G->listener_vt;
    if (!vt[2]) {
        vt[0] = 0;
        vt[1] = 0;
        vt[2] = (void *)listener_nothing;
        vt[3] = (void *)listener_nothing;
        vt[4] = (void *)knob_changed;
        vt[5] = (void *)slider_drag_started;
        vt[6] = (void *)slider_drag_ended;
    }
    return vt + 2;
}

void *argon_filter_new(size_t n)
{
    u8 *s = op_new(n + 0x10);
    for (size_t i = n; i < n + 0x10; i++)
        s[i] = 0;
    return s;
}

static void set_title(void *knob, const char *text)
{
    struct string s;
    string_ctor(&s, text);
    label_set_text(AT(knob, KNOB_TITLE), &s, 0);
    string_dtor(&s);
}

void *argon_filter_make(void *section, void *editor, int i, void *tree)
{
    void *ret = filter_make_stock(section, editor, i, tree);
    if (!on(F_FILTERS))
        return ret;
    struct fext *x = op_new(sizeof *x);
    x->listener = listener_vt();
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
        set_title(x->knob, "Distortion");
    }
    void *plotter = AT(section, FILTER_PLOTTER);
    if (plotter) {
        void *g = op_new(AFG_SIZE);
        afg_ctor(g, 0);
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
        if (x->graph)
            ((void (*)(void *))VT(x->graph)[VT_DELETE])(x->graph);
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
    void (*set_visible)(void *, int) = (void (*)(void *, int))VT(g)[VT_SET_VISIBLE];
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
    }
}
