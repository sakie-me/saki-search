// Copyright (C) 2026 SAKIΞ (https://sakie.me)
// SPDX-License-Identifier: GPL-3.0-only
// Additional terms (credits, name of modified versions): see NOTICE

// Same function as in kwin/saki-search/contents/code/main.js.
function sakiWindows(gone) {
    return workspace.stackingOrder
        .filter(w => w !== gone && (w.normalWindow || w.dialog) && !w.skipTaskbar && !w.skipSwitcher
                     && w.desktopFileName !== "saki-search")
        .map(w => ({ id: "0_" + w.internalId.toString(), title: w.caption,
                     desktop: w.desktopFileName || "", cls: w.resourceClass || "", name: w.resourceName || "" }));
}
function sakiPush(gone) {
    callDBus("app.saki.Search", "/Search", "app.saki.Search", "SetWindows", JSON.stringify(sakiWindows(gone)));
}
