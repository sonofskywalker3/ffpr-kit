using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using PrKit.Engine;

namespace JudgeRun
{
    // usage: JudgeRun <request.json> <answers.json>
    //
    // The request (tools/romjudge/run.py writes it; every address is a hex string, every byte string hex):
    //   rom       the ROM's file; mapper: hirom | exhirom | lorom
    //   ram       {address: bytes}: work RAM every job starts from, over `fill` (one byte, 00)
    //   parts     [{address: bytes}]: work RAM many jobs share: a job's `parts` names the ones laid over `ram` for it
    //   stubs     {address: "rng" | "span" | "say" | "rts" | "clc" | "sec"}: a routine answered here in place of its code.
    //             rng: A = the job's next random byte; span: A = a number from X to A, as far along as the next random byte is
    //             from 0 to 255 (X's low byte; both ends are in reach); say: A = the job's own `say`; clc / sec: returns
    //             with carry clear / set. An entry ending in "l" ("rngl") is one the game calls with JSL
    //   random    {"at", "length"}: the game's table of random bytes in the ROM: a read there is a random byte too
    //   jobs      [{ram, parts, regs {a x y p db d}, entry, random [bytes], say, read [[address, length]], steps}]: `random` is dealt
    //             round and round; `entry` is called with JSR (m8, x8 unless p says otherwise) and must return, or come
    //             to `stop`; "far": called with JSL; "trace": the answer has every instruction's address and registers
    //   watch     [addresses]: code a job is asked about: its answer names the ones it ran
    //   capture   {address: [[address, length]]}: each time a job comes to the first address, this memory as it is then
    // The answers: [{captured [[hex]], read [hex], ran [indexes into watch], steps, error}], in the jobs' order.
    static class Program
    {
        sealed class Bus : ISnesBus
        {
            readonly byte[] rom;
            readonly int[] pages;                  // by address >> 13: the ROM offset of the page, -1 none
            public readonly byte[] Ram = new byte[0x20000];
            readonly byte[] sram = new byte[0x2000];
            readonly byte[] regs = new byte[0x6000];
            readonly int randomAt, randomLength;
            public byte[] Random = { 128 };
            public int Dealt;
            ushort product, quotient;
            int m7a, m7Latch, port;     // port: where $2180 reads and writes work RAM ($2181-$2183)

            public Bus(byte[] rom, int[] pages, int randomAt, int randomLength)
            {
                this.rom = rom; this.pages = pages; this.randomAt = randomAt; this.randomLength = randomLength;
            }

            public void Start(byte[] ram, byte[] random)
            {
                Buffer.BlockCopy(ram, 0, Ram, 0, Ram.Length);
                Array.Clear(sram, 0, sram.Length);
                Array.Clear(regs, 0, regs.Length);
                product = quotient = 0; m7a = m7Latch = port = 0;
                Random = random; Dealt = 0;
            }

            public byte Deal() => Random[Dealt++ % Random.Length];

            public byte Read(int a)
            {
                int bank = a >> 16, at = a & 0xFFFF;
                if (bank == 0x7E || bank == 0x7F) return Ram[a - 0x7E0000];
                if ((bank & 0x40) == 0)
                {
                    if (at < 0x2000) return Ram[at];
                    if (at < 0x6000) return Register(at);
                    if (at < 0x8000) return sram[at - 0x6000];
                }
                int off = pages[a >> 13];
                if (off < 0) return 0;
                off += a & 0x1FFF;
                if (randomLength > 0 && off >= randomAt && off < randomAt + randomLength) return Deal();
                return off < rom.Length ? rom[off] : (byte)0;
            }

            byte Register(int at)
            {
                switch (at)
                {
                    case 0x2180: byte next = Ram[port]; port = (port + 1) & 0x1FFFF; return next;
                    case 0x4214: return (byte)quotient;
                    case 0x4215: return (byte)(quotient >> 8);
                    case 0x4216: return (byte)product;
                    case 0x4217: return (byte)(product >> 8);
                    case 0x2134: case 0x2135: case 0x2136:
                        return (byte)(((short)m7a * (sbyte)regs[0x211C - 0x2000]) >> 8 * (at - 0x2134));
                    default: return regs[at - 0x2000];
                }
            }

            public void Write(int a, byte v)
            {
                int bank = a >> 16, at = a & 0xFFFF;
                if (bank == 0x7E || bank == 0x7F) { Ram[a - 0x7E0000] = v; return; }
                if ((bank & 0x40) != 0) return;
                if (at < 0x2000) { Ram[at] = v; return; }
                if (at >= 0x8000) return;
                if (at >= 0x6000) { sram[at - 0x6000] = v; return; }
                regs[at - 0x2000] = v;
                switch (at)
                {
                    case 0x2180: Ram[port] = v; port = (port + 1) & 0x1FFFF; break;
                    case 0x2181: port = port & 0x1FF00 | v; break;
                    case 0x2182: port = port & 0x100FF | v << 8; break;
                    case 0x2183: port = port & 0xFFFF | (v & 1) << 16; break;
                    case 0x4203: product = (ushort)(regs[0x4202 - 0x2000] * v); break;
                    case 0x4206:
                        int by = regs[0x4204 - 0x2000] | regs[0x4205 - 0x2000] << 8;
                        quotient = v == 0 ? (ushort)0xFFFF : (ushort)(by / v);
                        product = v == 0 ? (ushort)by : (ushort)(by % v);
                        break;
                    case 0x211B: m7a = (v << 8 | m7Latch) & 0xFFFF; m7Latch = v; break;
                    case 0x211C: m7Latch = v; break;
                }
            }
        }

        static int Hex(string s) => Convert.ToInt32(s, 16);
        static byte[] Bytes(string s) => Convert.FromHexString(s);

        // where each 8 KB of the address space is in the ROM's file
        static int[] Pages(string mapper, int size)
        {
            var pages = new int[0x800];
            for (int p = 0; p < pages.Length; p++)
            {
                int bank = p >> 3, at = (p & 7) << 13, off;
                bool half = at >= 0x8000;
                if (bank == 0x7E || bank == 0x7F || (bank & 0x40) == 0 && !half) { pages[p] = -1; continue; }
                if (mapper == "lorom") off = half ? (bank & 0x7F) * 0x8000 + (at & 0x7FFF) : -1;
                else
                {
                    off = (bank & 0x3F) << 16 | at;
                    if (mapper == "exhirom" && bank < 0x80) off += 0x400000;
                }
                if (off >= size && size > 0) off %= size;
                pages[p] = off;
            }
            return pages;
        }

        sealed class Job
        {
            public byte[] Random;
            public byte Say;
            public (int At, byte[] Bytes)[][] Ram;      // its parts, then its own
            public (int At, int Length)[] Read;
            public HashSet<int> Stop;
            public int Entry, A, X, Y, P, Db, D, Limit;
            public bool Far, Trace;
        }

        static (int, byte[])[] Ram(JsonElement e) =>
            e.EnumerateObject().Select(p => (Hex(p.Name) & 0x1FFFF, Bytes(p.Value.GetString()))).ToArray();

        static (int, int)[] Reads(JsonElement e) =>
            e.EnumerateArray().Select(v => (Hex(v[0].GetString()) & 0x1FFFF, v[1].GetInt32())).ToArray();

        static string[] Dump(Bus bus, (int At, int Length)[] reads) => reads.Select(q => Convert.ToHexString(bus.Ram, q.At, q.Length)).ToArray();

        static int Int(JsonElement e, string key, int fallback) => e.TryGetProperty(key, out var v) ? v.GetInt32() : fallback;

        static int Main(string[] args)
        {
            using var doc = JsonDocument.Parse(File.ReadAllBytes(args[0]));
            var q = doc.RootElement;
            byte[] rom = File.ReadAllBytes(q.GetProperty("rom").GetString());
            if (rom.Length % 0x8000 == 0x200) rom = rom[0x200..];
            var pages = Pages(q.GetProperty("mapper").GetString(), rom.Length);
            var ram = new byte[0x20000];
            Array.Fill(ram, (byte)Int(q, "fill", 0));
            foreach (var (at, bytes) in Ram(q.GetProperty("ram"))) bytes.CopyTo(ram, at);
            var parts = q.TryGetProperty("parts", out var shared) ? shared.EnumerateArray().Select(Ram).ToArray() : Array.Empty<(int, byte[])[]>();
            var stubs = q.GetProperty("stubs").EnumerateObject().ToDictionary(p => Hex(p.Name), p => p.Value.GetString());
            var watch = q.TryGetProperty("watch", out var w) ? w.EnumerateArray().Select(v => Hex(v.GetString())).ToArray() : Array.Empty<int>();
            var watched = watch.Select((a, i) => (a, i)).ToDictionary(p => p.a, p => p.i);
            var capture = q.TryGetProperty("capture", out var cap) ? cap.EnumerateObject().ToDictionary(p => Hex(p.Name), p => Reads(p.Value))
                                                                   : new Dictionary<int, (int, int)[]>();
            int randomAt = 0, randomLength = 0;
            if (q.TryGetProperty("random", out var r)) { randomAt = Hex(r.GetProperty("at").GetString()); randomLength = r.GetProperty("length").GetInt32(); }
            var jobs = q.GetProperty("jobs").EnumerateArray().Select(j =>
            {
                var regs = j.TryGetProperty("regs", out var g) ? g : default;
                int Reg(string n, int f) => regs.ValueKind == JsonValueKind.Object ? Int(regs, n, f) : f;
                return new Job
                {
                    Random = j.GetProperty("random").EnumerateArray().Select(v => (byte)v.GetInt32()).ToArray(),
                    Say = (byte)Int(j, "say", 0),
                    Ram = (j.TryGetProperty("parts", out var over) ? over.EnumerateArray().Select(v => parts[v.GetInt32()]) : Array.Empty<(int, byte[])[]>())
                        .Append(Ram(j.GetProperty("ram"))).ToArray(),
                    Read = Reads(j.GetProperty("read")),
                    Entry = Hex(j.GetProperty("entry").GetString()), Stop = j.GetProperty("stop").EnumerateArray().Select(v => Hex(v.GetString())).ToHashSet(),
                    Far = j.TryGetProperty("far", out var far) && far.GetBoolean(),
                    Trace = j.TryGetProperty("trace", out var tr) && tr.GetBoolean(),
                    A = Reg("a", 0), X = Reg("x", 0), Y = Reg("y", 0), P = Reg("p", Cpu65816.MF | Cpu65816.XF),
                    Db = Reg("db", 0x7E), D = Reg("d", 0), Limit = Int(j, "steps", 400000),
                };
            }).ToArray();

            // the addresses anything happens at: a look at one array for each instruction, in place of four
            var marked = new bool[0x1000000];
            foreach (int at in stubs.Keys.Concat(watched.Keys).Concat(capture.Keys).Concat(jobs.SelectMany(j => j.Stop))) marked[at] = true;
            var answers = new object[jobs.Length];
            Parallel.For(0, jobs.Length, new ParallelOptions { MaxDegreeOfParallelism = Math.Max(1, Environment.ProcessorCount / 2) },
                () => new Bus(rom, pages, randomAt, randomLength),
                (i, _, bus) => { answers[i] = Run(bus, jobs[i], ram, marked, stubs, watched, capture); return bus; }, _ => { });
            File.WriteAllBytes(args[1], JsonSerializer.SerializeToUtf8Bytes(answers));
            return 0;
        }

        static void Load(Cpu65816 cpu, int value)
        {
            cpu.A = (cpu.A & 0xFF00) | value & 0xFF;
            cpu.SetNZ(value & 0xFF, true);
        }

        const int End = 0xFFFD;     // where the routine returns to: nothing is there

        static object Run(Bus bus, Job job, byte[] ram, bool[] marked, Dictionary<int, string> stubs, Dictionary<int, int> watched,
                          Dictionary<int, (int, int)[]> capture)
        {
            bus.Start(ram, job.Random);
            foreach (var part in job.Ram)
                foreach (var (at, bytes) in part) bytes.CopyTo(bus.Ram, at);
            int bank = job.Entry >> 16;
            var cpu = new Cpu65816(bus) { A = job.A, X = job.X, Y = job.Y, S = 0x1DFF, DP = job.D, DB = job.Db, PB = bank, PC = job.Entry & 0xFFFF };
            cpu.SetP(job.P);
            if (job.Far) cpu.Push8(bank);
            cpu.Push16(End - 1);
            int stack = cpu.S;
            var ran = new SortedSet<int>();
            var captured = new List<string[]>();
            var trace = job.Trace ? new List<string>() : null;
            string error = null;
            long steps = 0;
            try
            {
                for (; ; steps++)
                {
                    int pc = cpu.PC24;
                    bool here = marked[pc];
                    if (here && job.Stop.Contains(pc) || pc == (bank << 16 | End) && cpu.S > stack) break;
                    if (steps > job.Limit) { error = $"no return after {job.Limit} steps, at {pc >> 16:X2}/{pc & 0xFFFF:X4}"; break; }
                    trace?.Add($"{pc:X6} A{cpu.A:X4} X{cpu.X:X2} Y{cpu.Y:X2} P{cpu.P:X2}");
                    if (!here)
                    {
                        cpu.Step();
                        continue;
                    }
                    if (watched.TryGetValue(pc, out int seen)) ran.Add(seen);
                    if (capture.TryGetValue(pc, out var reads)) captured.Add(Dump(bus, reads));
                    if (stubs.TryGetValue(pc, out var stub))
                    {
                        bool far = stub.EndsWith("l", StringComparison.Ordinal);
                        string what = far ? stub[..^1] : stub;
                        switch (what)
                        {
                            case "rng": Load(cpu, bus.Deal()); break;
                            case "span":
                                int low = cpu.X & 0xFF, high = cpu.A & 0xFF;
                                Load(cpu, low + ((high - low) * bus.Deal() + 127) / 255);
                                break;
                            case "say": Load(cpu, job.Say); break;
                            case "clc": cpu.Flag(Cpu65816.C, false); break;
                            case "sec": cpu.Flag(Cpu65816.C, true); break;
                        }
                        cpu.PC = (cpu.Pull16() + 1) & 0xFFFF;
                        if (far) cpu.PB = cpu.Pull8();
                        continue;
                    }
                    cpu.Step();
                }
            }
            catch (Exception e) { error = e.Message; }
            return new { read = Dump(bus, job.Read), captured, ran, steps, error, trace };
        }
    }
}
