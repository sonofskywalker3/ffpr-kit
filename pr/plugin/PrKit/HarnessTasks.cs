using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using Il2CppInterop.Runtime;
using Last.Management;
using Object = UnityEngine.Object;

namespace PrKit
{
    // The harness's `fieldtasks`: what the field is waiting for. The main game's scenes run their work as task machines (a
    // map change is one machine: fade out, clear, load, music, fade in), each task a coroutine or a function that says when
    // it's done. A map load that never ends sits in one of them; this names it, with every running task under it:
    //   seq[ LoadMap@2 { par[ StopBgmWait@1 ] } ]    a machine in order or side by side, a coroutine at its step
    // Read straight from the objects' own fields, so any task of any Pixel Remaster shows, named by the game's classes.
    static class HarnessTasks
    {
        const int Deepest = 12;

        public static string Read(string[] a)
        {
            var main = Object.FindObjectOfType<MainGame>();
            if (main == null) return "fieldtasks: no main game";
            var seen = new HashSet<IntPtr>();
            string resident = main.residentMultiTask is { } r ? Machine(r.Pointer, seen, 0) : "none";
            string other = "";
            if (TaskManager.Instance is { } tm)
                other = $"; task manager: running {Items(Pointer(tm.Pointer, "runningTaskList"), seen, 0)}, asked {Items(Pointer(tm.Pointer, "requestTaskQueue"), seen, 0)}";
            return $"fieldtasks: field state {Harness.FieldState()}; {resident}{other}{Fade()}";
        }

        static string Fade()
        {
            try
            {
                var f = Il2CppSystem.Fade.FadeManager.Instance;
                return f == null ? "" : $"; fade {(f.IsStateFadeOut() ? "out" : f.IsStateFadeIn() ? "in" : "between")}, {(f.IsFadeFinish() ? "finished" : "going")}";
            }
            catch (Exception e) { return $"; fade ? ({e.Message})"; }
        }

        static string Machine(IntPtr machine, HashSet<IntPtr> seen, int depth)
        {
            if (!seen.Add(machine) || depth > Deepest) return "...";
            string running = Items(Pointer(machine, "runningTaskList"), seen, depth), asked = Items(Pointer(machine, "requestTaskQueue"), seen, depth);
            return $"{(Int(machine, "type") == 1 ? "par" : "seq")}{running}{(asked == "[]" ? "" : " asked " + asked)}";
        }

        static string Items(IntPtr list, HashSet<IntPtr> seen, int depth)
        {
            if (list == IntPtr.Zero) return "[]";
            IntPtr items = Pointer(list, "_items");
            int n = Int(list, "_size");
            var said = new List<string>();
            for (int i = 0; i < n && items != IntPtr.Zero; i++)
            {
                IntPtr task = Marshal.ReadIntPtr(items, 4 * IntPtr.Size + i * IntPtr.Size);   // an il2cpp array's first element
                if (task != IntPtr.Zero) said.Add(Task(task, seen, depth + 1));
            }
            return "[" + string.Join(", ", said) + "]";
        }

        static string Task(IntPtr task, HashSet<IntPtr> seen, int depth)
        {
            IntPtr work = Pointer(task, "handler");
            string status = $"#{Int(task, "<Status>k__BackingField")}";
            return work == IntPtr.Zero ? Name(task) + status + " (nothing left)" : Work(work, seen, depth) + status;
        }

        static string Work(IntPtr work, HashSet<IntPtr> seen, int depth)
        {
            var method = Pointer(work, "method");
            if (Field(work, "method_ptr", out _) && method != IntPtr.Zero)   // a delegate
                return Marshal.PtrToStringAnsi(IL2CPP.il2cpp_method_get_name(method)) + "()";
            if (Name(work) == "TaskMachine") return Machine(work, seen, depth);
            if (!seen.Add(work) || depth > Deepest) return Name(work) + "...";
            // a coroutine: its step, and the machines and coroutines it holds
            var inner = new List<string>();
            foreach (var (name, type, at) in Fields(work))
            {
                if (!type.EndsWith("TaskMachine", StringComparison.Ordinal) && !type.EndsWith("IEnumerator", StringComparison.Ordinal)
                    && !type.EndsWith("MapLoadProcessor", StringComparison.Ordinal)) continue;
                IntPtr held = Marshal.ReadIntPtr(work, at);
                if (held == IntPtr.Zero) continue;
                if (type.EndsWith("MapLoadProcessor", StringComparison.Ordinal)) held = Pointer(held, "<taskMachine>k__BackingField");
                if (held != IntPtr.Zero) inner.Add(Work(held, seen, depth + 1));
            }
            return $"{Name(work)}@{Int(work, "<>1__state")}{(inner.Count == 0 ? "" : " { " + string.Join(", ", inner) + " }")}";
        }

        // --- an object's fields, by the runtime's own tables ---

        static string Name(IntPtr o) => Marshal.PtrToStringAnsi(IL2CPP.il2cpp_class_get_name(IL2CPP.il2cpp_object_get_class(o))) ?? "?";

        static IEnumerable<(string Name, string Type, int At)> Fields(IntPtr o)
        {
            var found = new List<(string, string, int)>();
            for (IntPtr k = IL2CPP.il2cpp_object_get_class(o); k != IntPtr.Zero; k = IL2CPP.il2cpp_class_get_parent(k))
            {
                IntPtr at = IntPtr.Zero, f;
                while ((f = IL2CPP.il2cpp_class_get_fields(k, ref at)) != IntPtr.Zero)
                {
                    if ((IL2CPP.il2cpp_field_get_flags(f) & 0x10) != 0) continue;   // static
                    found.Add((Marshal.PtrToStringAnsi(IL2CPP.il2cpp_field_get_name(f)),
                               Marshal.PtrToStringAnsi(IL2CPP.il2cpp_type_get_name(IL2CPP.il2cpp_field_get_type(f))) ?? "",
                               (int)IL2CPP.il2cpp_field_get_offset(f)));
                }
            }
            return found;
        }

        static bool Field(IntPtr o, string name, out int at)
        {
            foreach (var f in Fields(o)) if (f.Name == name) { at = f.At; return true; }
            at = 0;
            return false;
        }

        static IntPtr Pointer(IntPtr o, string name) => o != IntPtr.Zero && Field(o, name, out int at) ? Marshal.ReadIntPtr(o, at) : IntPtr.Zero;
        static int Int(IntPtr o, string name) => o != IntPtr.Zero && Field(o, name, out int at) ? Marshal.ReadInt32(o, at) : -1;
    }
}
