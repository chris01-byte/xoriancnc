/*
 * Nachgebildete Mesa-Ethernetkarte für den echten Treiber hm2_eth aus LinuxCNC 2.9.4.
 *
 * Sie beantwortet seine Pakete (LBP16, UDP-Port 27181) und tut so viel, wie unsere Verdrahtung von der
 * Firmware HostMot2 benutzt: Schrittkanäle, Klemmen, Analogausgang, Watchdog und an der 7i76E die serielle
 * Leitung zu den Klemmen. Register und Abläufe stehen im Quelltext von LinuxCNC unter
 * src/hal/drivers/mesa-hostmot2. An einer echten Karte ist nichts davon geprüft.
 *
 * Aufruf: card_server WELTDATEI. Was um die Karte herum geschieht, steht in dieser gemeinsam benutzten Datei:
 * Schalter, Störungen und wo die Achsen wirklich stehen. Der Test schreibt und liest sie über World in mesa_rig.py.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <fcntl.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define CLOCK_HZ 1e8
#define NEVER 1e300
#define CHANNELS 8
#define SWITCHES 32

typedef struct {
    int32_t input, channel, direction, normally_closed;
    double position_mm;
} Switch;

/* Genau so steht sie auch als World in mesa_rig.py. */
typedef struct {
    /* Vom Test. */
    uint32_t board;           /* 0 = 7i76E, 1 = 7i95, 2 = 7i96S */
    uint32_t switched_on;     /* Zählt, wie oft die Karte frisch eingeschaltet wurde. */
    uint32_t current;         /* An diesen Eingängen ohne Schalter fließt Strom. */
    uint32_t broken;          /* Zu diesen ist der Draht gerissen. */
    uint32_t terminals_off;   /* Den Klemmen der 7i76E fehlen die 24 V. */
    uint32_t unplugged;       /* Das Netzwerkkabel ist ab. */
    uint32_t switch_count, unused;
    Switch switches[SWITCHES];
    double mm_per_step[CHANNELS], start_mm[CHANNELS];
    double watchdog_slack;    /* So viel länger wartet der Watchdog, denn der Rechner hat keinen Echtzeitkern. */
    /* Von der Karte. */
    uint32_t running;         /* = switched_on, sobald sie antwortet */
    uint32_t outputs;         /* Bit 0 bis 15: Klemmen, 16 und 17: spinena und spindir */
    uint32_t bitten;          /* Ihr Watchdog hat alle Ausgänge getrennt. */
    uint32_t requests;
    uint32_t times_ns[4];     /* des ersten Kanals: Puls, Pause, Richtung davor und danach */
    double place_mm[CHANNELS], steps_per_second[CHANNELS];
    double analog;            /* 0 bis 1 */
} World;

enum { BOARD_7I76E, BOARD_7I95, BOARD_7I96S };

/* Adressen der Register. Bei mehreren Kanälen folgt alle 4 Byte der nächste. */
enum {
    WATCHDOG_TIMEOUT = 0x0C00, WATCHDOG_STATUS = 0x0D00, WATCHDOG_RESET = 0x0E00,
    STEP_RATE = 0x2000, STEP_COUNT = 0x2100, STEP_SETUP = 0x2300, STEP_HOLD = 0x2400,
    STEP_LENGTH = 0x2500, STEP_SPACE = 0x2600, STEP_TIMER = 0x2A00,
    PWM_VALUE = 0x4100, PWM_ENABLE = 0x4500,
    LINK_COMMAND = 0x5B00, LINK_DATA = 0x5C00, LINK_STATUS = 0x5D00, LINK_USER = 0x5E00,
    RELAY_DATA = 0x7D00, RELAY_RATE = 0x7E00, FAST_DATA = 0x7F00,
    INPUT_CONTROL = 0x8500, INPUT_FILTERED = 0x8700, INPUT_RAW = 0x8800,
};

static volatile World *world;
static uint8_t readable[65536 + 64], written[65536 + 64]; /* was der Treiber liest und was er schrieb */
static uint8_t timer_area[256], eeprom[256], board_area[256], info[256];
static uint32_t board;
static int channels, inputs;

static double counted[CHANNELS], turned[CHANNELS]; /* Schritte: in der Karte gezählt, am Motor angekommen */
static double updated_at, watchdog_ends_at, watchdog_seconds, cycle_began_at;
static int bitten;

static uint8_t terminal[65536]; /* Speicher am anderen Ende der seriellen Leitung */
static uint32_t terminal_outputs;
static double terminals_heard_at;
static int link_runs;

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec + 1e-9 * (double)t.tv_nsec;
}
static uint32_t get(const uint8_t *memory, uint32_t address) {
    uint32_t value;
    memcpy(&value, memory + (address & 0xffff), 4);
    return value;
}
static void set(uint8_t *memory, uint32_t address, uint32_t value) {
    memcpy(memory + (address & 0xffff), &value, 4);
}

/* ---- Was die Karte zwischen zwei Paketen tut ---- */

static double rate_of(int channel) {
    return (double)(int32_t)get(written, STEP_RATE + 4u * (uint32_t)channel) * (CLOCK_HZ / 4294967296.0);
}
static uint32_t nanoseconds(uint32_t address) { return (get(written, address) & 0x3fff) * 10; }

static uint32_t switched_outputs(double t) {
    if (bitten) return 0;
    if (board == BOARD_7I76E) {
        /* Hört die Leitung auf, schalten die Klemmen selbst alles aus. */
        if (!link_runs || world->terminals_off || t - terminals_heard_at > 0.05) return 0;
        return (terminal_outputs & 0xffff) | ((terminal_outputs >> 28 & 3) << 16);
    }
    uint32_t relays = get(written, RELAY_RATE) & 0x1000 ? get(written, RELAY_DATA) : 0;
    return board == BOARD_7I95 ? relays & 0x3f : (relays & 0xf) | (get(written, FAST_DATA) & 0x30);
}
static double analog_part(uint32_t outputs) {
    /* An der 7i76E gibt es ohne spinena keine Spannung. */
    if (board == BOARD_7I76E) return outputs >> 16 & 1 ? (terminal_outputs >> 16 & 0xfff) / 4095.0 : 0.0;
    if (board == BOARD_7I96S && !bitten && get(written, PWM_ENABLE) & 1)
        return (get(written, PWM_VALUE) >> 16 & 0x7fff) / 4095.0;
    return 0.0;
}

static void advance(double t) {
    double elapsed = fmax(0.0, t - updated_at), driven = elapsed;
    updated_at = t;
    if (bitten) {
        driven = 0.0;
    } else if (t > watchdog_ends_at) {
        driven = fmax(0.0, watchdog_ends_at - (t - elapsed));
        bitten = 1;
        set(readable, WATCHDOG_STATUS, 1);
    }
    for (int i = 0; i < channels; i++) {
        uint32_t at = 4u * (uint32_t)i;
        double wanted = rate_of(i), shortest = 1e-9 * (nanoseconds(STEP_LENGTH + at) + nanoseconds(STEP_SPACE + at));
        double real = shortest > 0.0 ? copysign(fmin(fabs(wanted), 1.0 / shortest), wanted) : wanted;
        counted[i] += wanted * elapsed;
        turned[i] += real * driven;
        world->place_mm[i] = world->start_mm[i] + turned[i] * world->mm_per_step[i];
        world->steps_per_second[i] = bitten ? 0.0 : real;
    }
    world->bitten = (uint32_t)bitten;
    world->times_ns[0] = nanoseconds(STEP_LENGTH);
    world->times_ns[1] = nanoseconds(STEP_SPACE);
    world->times_ns[2] = nanoseconds(STEP_SETUP);
    world->times_ns[3] = nanoseconds(STEP_HOLD);
    world->outputs = switched_outputs(t);
    world->analog = analog_part(world->outputs);
}

/* Öffner an einem Eingang hängen in Reihe, Schließer nebeneinander. */
static uint32_t input_bits(void) {
    uint32_t bits = world->current;
    uint32_t used = 0;
    for (uint32_t k = 0; k < world->switch_count; k++) {
        volatile Switch *s = &world->switches[k];
        uint32_t bit = 1u << s->input;
        int actuated = (world->place_mm[s->channel] - s->position_mm) * s->direction >= 0;
        int flows = actuated != s->normally_closed;
        if (!(used & bit)) bits = flows ? bits | bit : bits & ~bit;
        else if (s->normally_closed && !flows) bits &= ~bit;
        else if (!s->normally_closed && flows) bits |= bit;
        used |= bit;
    }
    return bits & ~world->broken & (inputs < 32 ? (1u << inputs) - 1u : 0xffffffffu);
}

/* ---- Klemmen der 7i76E am Ende ihrer seriellen Leitung (sserial.c) ---- */

static int add_record(int at, uint8_t bits, uint8_t kind, uint8_t direction, float highest, int16_t address,
                      const char *unit, const char *name) {
    uint8_t *record = terminal + at;
    float lowest = 0.0f;
    record[0] = 0xA0, record[1] = bits, record[2] = kind, record[3] = direction;
    memcpy(record + 4, &lowest, 4), memcpy(record + 8, &highest, 4), memcpy(record + 12, &address, 2);
    int end = 14 + sprintf((char *)record + 14, "%s", unit) + 1;
    return at + end + sprintf((char *)record + end, "%s", name) + 1;
}
static void describe_terminals(void) {
    enum { OUT = 0x80, IN = 0x00, PAD = 0, BITS = 1, UNSIGNED = 2, BOOL = 7 };
    int record = 0x200, entry = 0x100;
#define LIST(...) (memcpy(terminal + entry, &(uint16_t){(uint16_t)record}, 2), entry += 2, record = add_record(record, __VA_ARGS__))
    memset(terminal, 0, sizeof terminal);
    LIST(16, BITS, OUT, 0.0f, 0x10, "none", "Output");
    LIST(12, UNSIGNED, OUT, 100.0f, 0x12, "RPM", "SpinOut");
    LIST(1, BOOL, OUT, 0.0f, 0x14, "none", "SpinEna");
    LIST(1, BOOL, OUT, 0.0f, 0x15, "none", "SpinDir");
    LIST(2, PAD, OUT, 0.0f, 0x16, "none", "Pad");
    LIST(32, BITS, IN, 0.0f, 0x18, "none", "Input");
    entry = 0x180; /* Dazwischen bleibt eine Null, sie beendet die erste Liste. */
    LIST(8, UNSIGNED, IN, 255.0f, 0x20, "none", "SWRevision");
    terminal[0x20] = 15;
}
static void obey_link(uint32_t command, double t) {
    enum { FIRMWARE_MAJOR = 3, FIRMWARE_MINOR = 2 };
    int is_transfer = command & 0x1000, is_cut = world->terminals_off != 0;
    set(readable, LINK_COMMAND, 0);
    if (command == 0x80000000u) return;
    if (command & 0x4000) {
        link_runs = 0;
    } else if ((command & 0xF000) == 0x2000) { /* Auskunft über die Leitung selbst */
        uint32_t place = command & 0xfff;
        uint32_t value = place == FIRMWARE_MAJOR ? 43 : place == FIRMWARE_MINOR ? 1 : place == 4 || place == 5 ? 0x40 : 0;
        set(readable, LINK_DATA, value);
    } else if (is_transfer && !link_runs) { /* Beim Einrichten liest der Treiber die Beschreibung der Klemmen. */
        uint32_t wanted = get(written, LINK_STATUS);
        if (wanted >> 24 == 0x4C || wanted >> 24 == 0x44) set(readable, LINK_USER, get(terminal, wanted & 0xffff));
    } else if (is_transfer && is_cut) {
        set(readable, LINK_DATA, 1), set(readable, LINK_STATUS, 0x2000);
    } else if (is_transfer) {
        set(readable, LINK_DATA, 0), set(readable, LINK_STATUS, 0);
        terminal_outputs = get(written, LINK_USER);
        terminals_heard_at = t;
        set(readable, LINK_USER, input_bits());
    } else if (command & 0x800) {
        int is_stop = (command & 0x700) == 0, is_setup = (command & 0x600) == 0x600;
        link_runs = !is_stop && !is_setup && !is_cut;
        if (is_stop) return;
        if (is_cut) {
            for (uint32_t i = 0; i < 3; i++) set(readable, LINK_USER + 0x100 * i, 0);
            return;
        }
        set(readable, LINK_DATA, 0), set(readable, LINK_STATUS, 0); /* Ein Fehler von früher zählt nicht mehr. */
        if (is_setup) {
            set(readable, LINK_USER, 0x12345678);
            memcpy(readable + LINK_USER + 0x100, "7I76", 4);
            set(readable, LINK_USER + 0x200, 0x180u << 16 | 0x100);
        }
    }
}

/* ---- Register ---- */

static void write_register(uint32_t address, uint32_t value, double t) {
    advance(t);
    set(written, address, value);
    if (address == WATCHDOG_TIMEOUT) {
        int is_off = value >> 31, is_forced = !is_off && value < 100;
        watchdog_seconds = is_off ? NEVER : (value + 1.0) / CLOCK_HZ * (is_forced ? 1.0 : world->watchdog_slack);
        watchdog_ends_at = is_off ? NEVER : is_forced ? t : t + watchdog_seconds;
    } else if (address == WATCHDOG_STATUS && !(value & 1)) {
        bitten = 0;
        set(readable, WATCHDOG_STATUS, 0);
        watchdog_ends_at = t + watchdog_seconds;
    } else if (address == WATCHDOG_RESET && !bitten) {
        watchdog_ends_at = t + watchdog_seconds;
    } else if (board == BOARD_7I76E && address == LINK_COMMAND) {
        obey_link(value, t);
    } else if ((board == BOARD_7I76E && address == LINK_DATA) || (address >= 0x1000 && address < 0x1500) ||
               (address >= 0x7000 && address < 0x7700 && address != 0x7300 && address != 0x7600)) {
        set(readable, address, value); /* Diese liest der Treiber so zurück, wie er sie schrieb. */
    }
}
static uint32_t read_register(uint32_t address, double t) {
    if (address >= STEP_COUNT && address < STEP_COUNT + 4u * (uint32_t)channels) {
        int channel = (int)(address - STEP_COUNT) / 4;
        double steps = counted[channel];
        /* Mit dpll.01 hält die Karte die Lage 50 µs vor dem Lesen fest. */
        if (get(written, STEP_TIMER) & 0x8000) steps -= rate_of(channel) * (t - cycle_began_at + 50e-6);
        return (uint32_t)(int64_t)llround(steps * 65536.0);
    }
    if (board != BOARD_7I76E && (address == INPUT_FILTERED || address == INPUT_RAW)) return input_bits();
    return get(readable, address);
}

/* ---- Wie sich die Karte vorstellt ---- */

static int modules, pins;

static void add_module(uint32_t tag, uint32_t version, uint32_t clock, uint32_t count, uint32_t address,
                       uint32_t registers, uint32_t strides, uint32_t per_channel) {
    uint32_t at = 0x440 + 12u * (uint32_t)modules++;
    set(readable, at, tag | version << 8 | clock << 16 | count << 24);
    set(readable, at + 4, address | registers << 16 | strides << 28);
    set(readable, at + 8, per_channel);
}
static void add_pin(uint32_t tag, uint32_t unit, uint32_t function) {
    set(readable, 0x600 + 4u * (uint32_t)pins++, 3u << 24 | unit << 16 | tag << 8 | function);
}

static void switch_on(void) {
    enum { WATCHDOG = 2, IO_PORT = 3, STEP = 5, PWM = 6, DPLL = 26, INPUT_MUX = 30, INPUT = 35, FAST_OUT = 45,
           LED = 128, SERIAL = 193, RELAY = 195, OUTPUT = 0x80 };
    static const struct { const char *name; int channels, inputs; uint32_t ports, width; } known[] = {
        {"7I76E-16", 5, 32, 3, 17}, {"7I95", 6, 24, 2, 29}, {"7I96S", 5, 11, 3, 17}};
    board = world->board < 3 ? world->board : 0;
    channels = known[board].channels, inputs = known[board].inputs;
    uint32_t ports = known[board].ports, width = known[board].width;

    memset(readable, 0, sizeof readable), memset(written, 0, sizeof written), memset(info, 0, sizeof info);
    memset(counted, 0, sizeof counted), memset(turned, 0, sizeof turned);
    modules = pins = bitten = link_runs = 0;
    terminal_outputs = 0;
    watchdog_ends_at = watchdog_seconds = NEVER;
    updated_at = cycle_began_at = now();

    strcpy((char *)info, known[board].name);
    memcpy(eeprom + 2, (uint8_t[]){9, 9, 9, 9, 9, 2}, 6);
    set(readable, 0x100, 0x55AACAFE);
    memcpy(readable + 0x104, "HOSTMOT2", 8);
    set(readable, 0x10C, 0x400);
    uint32_t identity[] = {3, 0x40, 0x200, 0, 0, 16, 256, ports, ports * width, width, 100000000, 200000000,
                           4, 0x40, 0x100, 4};
    memcpy(readable + 0x400, identity, sizeof identity);
    memcpy(readable + 0x40C, "MESATEST", 8);

    add_module(WATCHDOG, 0, 1, 1, 0x0C00, 3, 0, 0);
    add_module(IO_PORT, 0, 1, ports, 0x1000, 5, 0, 0x1F);
    add_module(DPLL, 0, 1, 1, 0x7000, 7, 0, 0);
    add_module(STEP, 2, 1, (uint32_t)channels, 0x2000, 10, 0, 0x1FF);
    if (board == BOARD_7I76E) {
        add_module(SERIAL, 0, 1, 1, 0x5B00, 6, 1, 0x3C);
        for (uint32_t i = 0; i < 5; i++) add_pin(STEP, i, OUTPUT | 2), add_pin(STEP, i, OUTPUT | 1);
        add_pin(SERIAL, 0, OUTPUT | 1), add_pin(SERIAL, 0, 1), add_pin(SERIAL, 0, OUTPUT | 2), add_pin(SERIAL, 0, 2);
    } else if (board == BOARD_7I95) {
        add_module(INPUT_MUX, 0, 1, 1, 0x8500, 5, 0, 0);
        add_module(RELAY, 0, 1, 1, 0x7D00, 2, 0, 0);
        for (uint32_t i = 0; i < 6; i++) add_pin(STEP, i, OUTPUT | 1), add_pin(STEP, i, OUTPUT | 2);
        for (uint32_t i = 1; i <= 6; i++) add_pin(RELAY, 0, OUTPUT | i);
        for (uint32_t i = 1; i <= 5; i++) add_pin(INPUT_MUX, 0, OUTPUT | i);
        add_pin(INPUT_MUX, 0, 1);
    } else {
        add_module(INPUT, 0, 1, 1, 0x8500, 5, 0, 0);
        add_module(RELAY, 0, 1, 1, 0x7D00, 2, 0, 0);
        add_module(FAST_OUT, 0, 1, 1, 0x7F00, 1, 0, 0);
        add_module(PWM, 0, 2, 1, 0x4100, 5, 0, 3);
        for (uint32_t i = 1; i <= 11; i++) add_pin(INPUT, 0, i);
        for (uint32_t i = 1; i <= 4; i++) add_pin(RELAY, 0, OUTPUT | i);
        for (uint32_t i = 5; i <= 6; i++) add_pin(FAST_OUT, 0, OUTPUT | i);
        for (uint32_t i = 0; i < 5; i++) add_pin(STEP, i, OUTPUT | 1), add_pin(STEP, i, OUTPUT | 2);
        add_pin(PWM, 0, OUTPUT | 1);
    }
    add_module(LED, 0, 1, 1, 0x0200, 1, 0, 0);
    if (board != BOARD_7I76E) set(readable, INPUT_CONTROL, (uint32_t)inputs - 1);
    set(readable, 0x7300, 42);
    while (pins < (int)(ports * width)) add_pin(0, 0, 0);
    describe_terminals();
    world->running = world->switched_on;
}

/* ---- Pakete (LBP16) ---- */

static size_t answer(const uint8_t *packet, size_t length, uint8_t *reply, double t) {
    size_t at = 0, end = 0;
    int is_read = 0;
    while (at + 2 <= length) {
        uint32_t command = packet[at] | (uint32_t)packet[at + 1] << 8, address = 0;
        at += 2;
        if (command & 0x4000) address = packet[at] | (uint32_t)packet[at + 1] << 8, at += 2;
        size_t size = (size_t)1 << (command >> 8 & 3), count = command & 0x7f;
        uint32_t area = command >> 10 & 7;
        uint8_t *memory = area == 2 ? eeprom : area == 4 ? timer_area : area == 6 ? board_area : area == 7 ? info : NULL;
        for (size_t i = 0; i < count; i++) {
            uint32_t value = 0;
            if (command & 0x8000) {
                memcpy(&value, packet + at, size);
                if (area == 0) write_register(address, value, t);
                else if (memory) memcpy(memory + (address & 0xff), &value, size);
                at += size;
            } else {
                is_read = 1;
                if (area == 0) value = read_register(address, t);
                else if (memory) memcpy(&value, memory + (address & 0xff), size);
                memcpy(reply + end, &value, size);
                end += size;
            }
            if (command & 0x80) address += (uint32_t)size;
        }
    }
    /* Daran merkt die Karte, wann der Treiber im Takt liest. */
    if (is_read && length > 40) {
        double late = t - (cycle_began_at + 1e-3);
        cycle_began_at = fabs(late) > 0.4e-3 ? t : cycle_began_at + 1e-3 + 0.02 * late;
        world->requests++;
    }
    return end;
}

int main(int argc, char **argv) {
    int file = argc == 2 ? open(argv[1], O_RDWR) : -1;
    if (file < 0 || ftruncate(file, sizeof(World))) return 2;
    world = mmap(NULL, sizeof(World), PROT_READ | PROT_WRITE, MAP_SHARED, file, 0);
    int network = socket(AF_INET, SOCK_DGRAM, 0);
    struct sockaddr_in here = {.sin_family = AF_INET, .sin_port = htons(27181)};
    struct timeval patience = {0, 1000};
    setsockopt(network, SOL_SOCKET, SO_RCVTIMEO, &patience, sizeof patience);
    if (world == MAP_FAILED || bind(network, (void *)&here, sizeof here)) return 3;
    switch_on();
    for (;;) {
        static uint8_t packet[2048], reply[2048];
        struct sockaddr_in from;
        socklen_t from_length = sizeof from;
        ssize_t length = recvfrom(network, packet, sizeof packet, 0, (void *)&from, &from_length);
        if (world->running != world->switched_on) switch_on();
        double t = now();
        advance(t);
        if (length < 4 || world->unplugged) continue;
        size_t end = answer(packet, (size_t)length, reply, t);
        advance(t);
        if (end > 0) sendto(network, reply, end, 0, (void *)&from, from_length);
    }
}
