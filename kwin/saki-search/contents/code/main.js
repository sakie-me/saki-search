// Copyright (C) 2026 SAKIΞ (https://sakie.me)
// SPDX-License-Identifier: GPL-3.0-only
// Additional terms (credits, name of modified versions): see NOTICE

// Send the open windows over D-Bus: asking KWin's window runner takes about 0.8 s.
function sakiWindows(gone) {
    // Bottom to top: an app's last window is the one used last.
    return workspace.stackingOrder
        .filter(w => w !== gone && (w.normalWindow || w.dialog) && !w.skipTaskbar && !w.skipSwitcher
                     && w.desktopFileName !== "saki-search")
        .map(w => ({ id: "0_" + w.internalId.toString(), title: w.caption,
                     desktop: w.desktopFileName || "", cls: w.resourceClass || "", name: w.resourceName || "" }));
}
function sakiPush(gone) {
    callDBus("app.saki.Search", "/Search", "app.saki.Search", "SetWindows", JSON.stringify(sakiWindows(gone)));
}

// Hide the search from the task list: Plasma holds back notifications for a full screen app.
function hideSearch(w) {
    if (w.desktopFileName === "saki-search") w.skipTaskbar = w.skipSwitcher = w.skipPager = true;
}

function watch(w) {
    if (!w) return;
    hideSearch(w);
    w.desktopFileNameChanged.connect(() => hideSearch(w));
    w.captionChanged.connect(() => sakiPush());
    w.desktopFileNameChanged.connect(() => sakiPush());
    w.skipTaskbarChanged.connect(() => sakiPush());
}
workspace.windowList().forEach(watch);
workspace.windowAdded.connect(w => { watch(w); sakiPush(); });
workspace.windowRemoved.connect(w => sakiPush(w));
// Focus changes the stacking order.
workspace.windowActivated.connect(() => sakiPush());
sakiPush();

// Meta alone; the installer frees the key first.
registerShortcut("Saki search", "Saki Search", "Meta",
                 () => callDBus("app.saki.Search", "/Search", "app.saki.Search", "Toggle"));
