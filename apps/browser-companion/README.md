# Browser companion guard prototype

This unpacked MV3 prototype runs locally and stays idle until the user
explicitly enables its current tab in the extension popup. Confirmation is
required for each bounded scroll. The banner identifies control, and Stop
or Alt+Shift+X clears permission. A navigation or tab closure invalidates it.
The prototype sends no page data or credential over the network.

Typing, navigation, clicks, downloads, credential fields, payment fields,
purchases, sends and deletes are unavailable. There is no model connection
or desktop control. A full release requires reviewed pairing, per-origin
permissions, distribution signing, and extension lifecycle testing.
