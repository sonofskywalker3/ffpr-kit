using System;
using System.Reflection;
using HarmonyLib;
using Last.UI.KeyInput;
using UnityEngine;

namespace PrKit
{
    // The title screen for the harness's own commands (`newgame`, `load`): through its menu, as a player goes.
    //
    // FF V and VI play a show of their own on the title: the logo sequence after the game's start, and the idle demo once
    // the title is left alone. A key opens the title's menu, and that ends the show. A command given straight to the idle
    // title doesn't: every state but the menu's counts as idle there, so the show runs on under a New Game on its way. It
    // fades the screen out and back in and starts the title's song; done at the wrong moment, the new field never comes
    // ("map 0, field state ChangeMap": FF V, 3 of 216 launches, 2026-12-25..27). A player can't choose New Game without the
    // menu, so none gets there.
    static class HarnessTitle
    {
        const int MenuFrames = 3;           // the menu open this long: the show has seen it, whichever of the two updates first
        const string Idle = "None", Menu = "Select", Held = "?";    // held: the title's states stand still while the show ends
        static readonly MethodInfo loaded = AccessTools.Method(typeof(TitleWindowController), "PreloadCheck"),  // FF V, VI
                                   opens = AccessTools.Method(typeof(TitleWindowController), "ChangeStateFromNoneToSelect");   // too
        static int menuFrames;

        // Every frame before a command to the title: false while its menu isn't there yet (opened here from the idle title
        // once a key would open it; that also ends a show already on). A title past its menu (a New Game under way) needs none.
        public static bool AtMenu(TitleWindowController title)
        {
            string state = Harness.TitleState(title);
            bool takes = Takes(title);
            if (state == Idle && takes) OpenMenu(title);
            menuFrames = state == Menu && takes ? menuFrames + 1 : 0;
            return state == Menu ? menuFrames >= MenuFrames : state != Idle && state != Held;
        }

        // While AtMenu says no: null to go on waiting, else why it never came
        public static string WhyNot(TitleWindowController title, float waited) =>
            waited > 60f ? $"error: the title's menu didn't open (title state {Harness.TitleState(title)})" : null;

        // the idle title's own two questions before it answers a key
        static bool Takes(TitleWindowController title) =>
            Il2CppSystem.Fade.FadeManager.Instance?.IsFadeFinish() == true && loaded?.Invoke(title, null) is not false;

        // what it does at a key: its own method where it has one, else only the change of state
        static void OpenMenu(TitleWindowController title)
        {
            if (opens != null) opens.Invoke(title, null);
            else title.stateMachine.Change(Enum.Parse<TitleWindowController.State>(Menu));
        }
    }
}
