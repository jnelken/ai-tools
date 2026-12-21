// Runs in the browser. Count occupied cells once even when labels and icons overlap.
export function workingSpace({ scope, content, rows }) {
  const root = scope ? document.querySelector(scope) : document.body;
  const region = content ? root.querySelector(content) : root;
  if (content && root.querySelectorAll(content).length > 1)
    throw new Error("Ambiguous content region: " + content);
  if (!region) throw new Error("Missing content region: " + content);
  const viewport = { left: 0, top: 0, right: innerWidth, bottom: innerHeight };
  function intersect(a, b) {
    return {
      left: Math.max(a.left, b.left), top: Math.max(a.top, b.top),
      right: Math.min(a.right, b.right), bottom: Math.min(a.bottom, b.bottom),
    };
  }
  function innerEdges(start, end, startBorder, endBorder, clientStart, clientSize, offsetSize) {
    // Client and offset sizes ignore transforms. Keep the existing client box
    // calculation when the bounding rect and layout sizes differ.
    if (Math.round(end - start) !== offsetSize) return [start + clientStart, start + clientStart + clientSize];

    const paddingStart = start + startBorder;
    const paddingEnd = end - endBorder;
    // Compare rounded sizes to isolate scrollbar gutters. Clip at the original
    // fractional padding edges, including when the client size rounds down.
    const leadingGutter = Math.max(0, clientStart - Math.round(startBorder));
    const trailingGutter = Math.max(0, Math.round(paddingEnd - paddingStart) - clientSize - leadingGutter);
    return [paddingStart + leadingGutter, paddingEnd - trailingGutter];
  }
  function clip(element, rect) {
    let box = intersect(rect, viewport);
    for (let parent = element.parentElement; parent; parent = parent.parentElement) {
      const style = getComputedStyle(parent);
      if (style.overflowX === "visible" && style.overflowY === "visible") continue;
      const bounds = parent.getBoundingClientRect();
      const [left, right] = style.overflowX === "visible" ? [box.left, box.right] : innerEdges(
        bounds.left, bounds.right, parseFloat(style.borderLeftWidth), parseFloat(style.borderRightWidth),
        parent.clientLeft, parent.clientWidth, parent.offsetWidth,
      );
      const [top, bottom] = style.overflowY === "visible" ? [box.top, box.bottom] : innerEdges(
        bounds.top, bounds.bottom, parseFloat(style.borderTopWidth), parseFloat(style.borderBottomWidth),
        parent.clientTop, parent.clientHeight, parent.offsetHeight,
      );
      box = intersect(box, { left, right, top, bottom });
    }
    return box;
  }
  const visible = element => element.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true });
  // Compare page chrome separately from the chosen work area. A panel can
  // contain additional toolbars that consume most of its usable space.
  const panel = [...document.querySelectorAll('[role="tabpanel"]')].find(element =>
    !element.hidden && element.dataset.state !== "inactive" && element.getClientRects().length > 0 &&
    (element.contains(region) || region.contains(element)));
  const main = region.closest("main") || region.querySelector("main");
  const pageRegion = panel || main;
  let page = null;
  if (pageRegion) {
    const box = clip(pageRegion, pageRegion.getBoundingClientRect());
    const available = box.right > box.left ? Math.max(0, box.bottom - box.top) : 0;
    page = { region: panel ? "tabpanel" : "main", height: Math.round(available), share: available / innerHeight };
  }
  const area = clip(region, region.getBoundingClientRect());
  const height = Math.max(0, area.bottom - area.top);
  const width = Math.max(0, area.right - area.left);
  if (!visible(region) || !width || !height) return { page, measured: false, reason: "Content outside visible area" };

  const scopeBox = clip(root, root.getBoundingClientRect());
  const scopeWidth = Math.max(0, scopeBox.right - scopeBox.left);
  const cell = 4;
  const columns = Math.ceil(width / cell);
  const cells = new Uint8Array(columns * Math.ceil(height / cell));
  function mark(element, rect) {
    const box = intersect(clip(element, rect), area);
    if (box.right <= box.left || box.bottom <= box.top) return;
    const first = Math.floor((box.left - area.left) / cell);
    const end = Math.ceil((box.right - area.left) / cell);
    for (let y = Math.floor((box.top - area.top) / cell); y < (box.bottom - area.top) / cell; y++) {
      cells.fill(1, y * columns + first, y * columns + end);
    }
  }
  const walker = document.createTreeWalker(region, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!node.textContent.trim() || !visible(node.parentElement)) continue;
    range.selectNodeContents(node);
    for (const rect of range.getClientRects()) mark(node.parentElement, rect);
  }
  for (const element of region.querySelectorAll("img, svg, input, textarea, select, video, canvas")) {
    if (visible(element)) mark(element, element.getBoundingClientRect());
  }
  const rowNodes = region.querySelectorAll(rows || 'tbody tr, [role="row"], li, [role="listitem"]');
  if (rows && !rowNodes.length) throw new Error("Missing rows: " + rows);
  let fullRows = 0;
  let partialRows = 0;
  for (const row of rowNodes) {
    if (!visible(row) || (!rows && row.querySelector('li, [role="listitem"], [role="columnheader"]'))) continue;
    const rect = row.getBoundingClientRect();
    const box = intersect(area, clip(row, rect));
    if (box.bottom <= box.top || box.right <= box.left) continue;
    if (box.top === rect.top && box.bottom === rect.bottom) fullRows++;
    else partialRows++;
  }
  const occupied = cells.reduce((sum, value) => sum + value, 0);
  return {
    page, measured: true, viewport: [innerWidth, innerHeight], top: Math.round(area.top),
    width: Math.round(width), scopeWidth: Math.round(scopeWidth),
    height: Math.round(height), viewportPercent: Math.round(100 * height / innerHeight),
    occupiedPercent: Math.round(100 * occupied / cells.length),
    fullRows, partialRows, rowCandidates: rowNodes.length,
  };
}
