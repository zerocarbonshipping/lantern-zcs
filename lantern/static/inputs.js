// The input side: the selected run's deck as a tree unfolded on demand, or searched, and a figure of the input clicked.
// It shares the runs, the toolbar and the figure with the output side; app.js calls in where the side matters.
let side = "outputs";
let treeKey = null; // the runs the tree was built for
let currentInputs = []; // the ids of the inputs drawn, several when compared
let pickedInputs = []; // the ids last asked for, which a quick Ctrl-click adds to before they are drawn
let inputColors = {}; // the colour of each input compared, by id
let inputRequests = 0;
let deckShown = false; // the selected run's deck is shown, so it can be searched
let searchRequests = 0;
let searchTimer = null;
let treeScroll = 0; // where the tree was scrolled to when a search took its place

try {
  side = localStorage.getItem("lantern.side") || side;
} catch {}

// the address names the side, and on the input side the inputs drawn and their view: #inputs?id=Fleet:feeders&view=table
function address() {
  const [name, rest] = location.hash.slice(1).split("?");
  const params = new URLSearchParams(rest);
  return { side: name, ids: params.getAll("id"), view: params.get("view") };
}

if (["inputs", "outputs"].includes(address().side)) side = address().side;

function setupInputs() {
  ($("side").querySelector(`input[value="${side}"]`) || $("side").querySelector("input")).checked = true;
  $("side").onchange = (e) => {
    side = e.target.value;

    try {
      localStorage.setItem("lantern.side", side);
    } catch {}

    history.replaceState(null, "", `#${side}`);
    render();
  };

  $("search-text").oninput = () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(search, 200); // once typing pauses
  };

  $("search-text").onkeydown = (e) => {
    if (e.key !== "Escape") return;
    e.stopPropagation(); // the page's own Escape is the output side's, to close a panel
    $("search-text").value = "";
    $("search-type").value = "";
    search();
  };

  $("search-type").onchange = () => search();
}

function showSide() {
  const inputs = side === "inputs";
  $("plots").hidden = inputs;
  $("notes").hidden = !inputs;
  $("pick").hidden = true;
  $("note").textContent = "";
  showSearch();
}

const searching = () => Boolean($("search-text").value.trim() || $("search-type").value);

// on the input side the tree shows, or a search's results in its place; the tree is scrolled back to where it was
function showSearch() {
  const nav = $("tree").parentElement;
  const inputs = side === "inputs";
  const results = inputs && deckShown && searching();
  const [leaving, returning] = [results && !$("tree").hidden, inputs && !results && !$("results").hidden];

  if (leaving) treeScroll = nav.scrollTop;
  $("search").hidden = !inputs || !deckShown;
  $("tree").hidden = !inputs || results;
  $("results").hidden = !results;
  if (returning) nav.scrollTop = treeScroll;
}

function forgetTree() {
  treeKey = null;
}

async function renderInputs() {
  $("empty").hidden = runs.length > 0;
  $("panel").hidden = true;
  const key = JSON.stringify(runs);

  // the tree keeps what is unfolded while the runs stay the same
  if (key !== treeKey) {
    // the first build, or one after a refresh, draws the inputs the address names; other runs start from none
    const linked = address();
    const ids = treeKey === null && linked.side === "inputs" ? linked.ids : [];
    [currentInputs, pickedInputs, inputColors] = [[], [], {}];
    treeKey = key;
    await buildTree();
    if (ids.length) return showInputs(ids, linked.view);
  }

  if (currentInputs.length) return showInputs(currentInputs, $("view").value);

  $("pick").hidden = !runs.length;
  $("toolbar").hidden = true;
  Plotly.purge($("figure"));
  $("figure").style.minHeight = "";
}

async function buildTree() {
  // a big deck takes seconds to read the first time: the tree says so, if it takes long enough to notice
  const hint = Object.assign(document.createElement("p"), { className: "hint", textContent: "Reading the deck…" });
  const reading = setTimeout(() => $("tree").replaceChildren(hint), 300);
  const state = await api(`/api/inputs?${query({ run: runs })}`).finally(() => clearTimeout(reading));
  const note = ({ text, warning }) => Object.assign(document.createElement("p"), { textContent: text, className: warning ? "warning" : "" });
  $("notes").replaceChildren(...state.notes.map(note));

  // the types to narrow a search to are the deck's; the one picked stays while the deck has it
  const [type, types] = [$("search-type").value, Object.entries(state.types)];
  $("search-type").replaceChildren(new Option("All types", ""), ...types.map(([name, count]) => new Option(`${name} (${count})`, name)));
  $("search-type").value = types.some(([name]) => name === type) ? type : "";
  deckShown = !state.message;

  if (state.message) {
    $("tree").replaceChildren(Object.assign(document.createElement("p"), { className: "hint", textContent: state.message }));
    return showSearch();
  }

  $("tree").replaceChildren(rowList(state.roots));
  await search(); // a search kept from other runs lists what it finds in this one
}

// a search lists the rows it finds in the tree's place, as the tree has them; with no words and no type, the tree is back
async function search() {
  clearTimeout(searchTimer);
  const request = ++searchRequests;

  if (!searching() || !deckShown) {
    $("results").replaceChildren();
    return showSearch();
  }

  let found;

  try {
    found = await api(`/api/inputs/search?${query({ run: runs, q: $("search-text").value.trim(), type: $("search-type").value })}`);
  } catch (error) {
    if (request === searchRequests) $("message").textContent = error.message;
    return;
  }

  if (request !== searchRequests || !searching()) return; // only the latest search is listed, if it is not cleared
  const hint = (text) => Object.assign(document.createElement("p"), { className: "hint", textContent: text });
  const list = document.createElement("ul");
  list.append(...found.hits.map(({ row, of }) => rowItem(row, of)));
  const more = found.count > found.hits.length ? [hint(`Showing ${found.hits.length} of ${found.count}: narrow the search or pick a type`)] : [];
  $("results").replaceChildren(...(found.count ? [list] : [hint("Nothing matches")]), ...more);
  showSearch();
  $("results").parentElement.scrollTop = 0;
}

function rowList(rows) {
  const list = document.createElement("ul");
  list.append(...rows.map((row) => rowItem(row)));
  return list;
}

// a row unfolds when it holds more rows, and draws its input when it is a leaf or an expression; a search's row says what
// it is of, the node an attribute is set on or a node's type
function rowItem(row, of = null) {
  const item = document.createElement("li");
  const line = Object.assign(document.createElement("div"), { className: "row" });
  const toggle = Object.assign(document.createElement("button"), { className: "toggle", textContent: row.expandable ? "▸" : "", tabIndex: -1 });
  const label = Object.assign(document.createElement("button"), { className: "label", title: row.id });
  label.dataset.id = row.id;
  markInput(label);
  label.append(Object.assign(document.createElement("span"), { textContent: row.label }));

  if (of) label.append(Object.assign(document.createElement("small"), { className: "of", textContent: of }));

  if (row.node_type && row.kind !== "node") label.append(Object.assign(document.createElement("small"), { className: "tag", textContent: row.node_type }));
  if (row.preview) label.append(Object.assign(document.createElement("small"), { textContent: row.preview }));

  let unfolding = false; // its rows are asked for: a second click before they come, as a double-click's, is the same
  const unfold = async () => {
    let children = item.querySelector(":scope > ul");

    if (!children) {
      if (unfolding) return;
      unfolding = true;

      try {
        children = rowList(await api(`/api/inputs/children?${query({ run: runs, id: row.id })}`));
      } catch (error) {
        $("message").textContent = error.message;
        return;
      } finally {
        unfolding = false;
      }

      children.hidden = true;
      item.append(children);
    }

    children.hidden = !children.hidden;
    toggle.textContent = children.hidden ? "▸" : "▾";
  };

  // an expression does both: its arrow unfolds its calculators, its name draws its value
  toggle.onclick = () => row.expandable && unfold();
  label.onclick = (e) => (row.expandable && !row.plottable ? unfold() : pickInput(row.id, e));
  line.append(toggle, label);
  item.append(line);
  return item;
}

// a click draws an input; Ctrl-click (⌘-click on a Mac) adds one to the figure to compare, or takes it out
function pickInput(id, event) {
  if (!(event.ctrlKey || event.metaKey)) return showInputs([id]);
  const next = pickedInputs.includes(id) ? pickedInputs.filter((i) => i !== id) : [...pickedInputs, id];
  if (next.length) showInputs(next, $("view").value);
}

// inputs that cannot share a figure keep the figure drawn, and the message says why
async function showInputs(ids, view = null) {
  const request = ++inputRequests;
  pickedInputs = ids;
  let figure;

  try {
    figure = await api(`/api/inputs/figure?${query({ run: runs, id: ids, view })}`);
  } catch (error) {
    if (request === inputRequests) {
      $("message").textContent = error.message;
      pickedInputs = currentInputs;
      // with nothing drawn, as after a link to inputs that are not in the deck, the page still says what to do
      if (!currentInputs.length) $("pick").hidden = !runs.length;
    }

    return;
  }

  if (request !== inputRequests || side !== "inputs") return; // only the latest request is drawn
  currentInputs = ids;
  const meta = figure.layout.meta;

  inputColors = meta.colors;
  for (const button of document.querySelectorAll("#tree button.label, #results button.label")) markInput(button);

  history.replaceState(null, "", `#inputs?${query({ id: ids, view: meta.view })}`);
  $("pick").hidden = true;
  $("message").textContent = "";
  $("toolbar").hidden = false;
  $("title").textContent = meta.title;
  $("note").textContent = meta.note || "";
  $("view").hidden = meta.views.length < 2;
  $("view").replaceChildren(...meta.views.map(([value, title]) => new Option(title, value, false, value === meta.view)));
  $("panel").hidden = true;
  $("figure").style.minHeight = "";

  Object.assign(figure.layout, size(), dark() ? darkLayout(figure.layout) : {});
  figure.layout.uirevision = JSON.stringify([ids, meta.view]);
  tableColors(figure.data);
  const params = query({ run: runs, id: ids });
  const filename = ids.map((id) => id.replaceAll(/[/:]/g, "_")).join("+");
  const config = {
    displaylogo: false, toImageButtonOptions: { filename, scale: 2 },
    modeBarButtons: modebarButtons(filename, params, figure.layout, () => showInputs(ids, meta.view), `/api/inputs/table.csv?${params}`),
  };
  await Plotly.react($("figure"), figure.data, figure.layout, config);
  $("figure").removeAllListeners("plotly_click");
}

// the inputs drawn are marked in the tree and a search's results, also where a row unfolded later shows one, in their
// colour where compared
function markInput(button) {
  const color = inputColors[button.dataset.id];
  button.classList.toggle("active", currentInputs.includes(button.dataset.id));
  button.classList.toggle("colored", Boolean(color));
  button.style.setProperty("--color", color || "");
}

function redrawInput(view = $("view").value) {
  if (currentInputs.length && runs.length) showInputs(currentInputs, view);
}

// a table in the page's colours, bright or dark
function tableColors(traces) {
  const [fg, surface, line, tint] = ["--fg", "--surface", "--line", "--tint"].map(pageColor);

  for (const trace of traces.filter((t) => t.type === "table")) {
    trace.header = { ...trace.header, fill: { color: tint }, line: { color: line }, font: { color: fg } };
    trace.cells = { ...trace.cells, fill: { color: surface }, line: { color: line }, font: { color: fg } };
  }
}
