// The input side: the selected run's deck as a tree unfolded on demand, and a figure of the input clicked.
// It shares the runs, the toolbar and the figure with the output side; app.js calls in where the side matters.
let side = "outputs";
let treeKey = null; // the runs the tree was built for
let currentInput = null; // the id of the input drawn
let inputRequests = 0;

try {
  side = localStorage.getItem("lantern.side") || side;
} catch {}

// the address names the side, and on the input side the input drawn and its view: #inputs?id=Fleet:feeders&view=table
function address() {
  const [name, rest] = location.hash.slice(1).split("?");
  const params = new URLSearchParams(rest);
  return { side: name, id: params.get("id"), view: params.get("view") };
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
}

function showSide() {
  const inputs = side === "inputs";
  $("plots").hidden = inputs;
  $("tree").hidden = !inputs;
  $("notes").hidden = !inputs;
  $("pick").hidden = true;
  $("note").textContent = "";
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
    // the first build, or one after a refresh, draws the input the address names; other runs start from none
    const linked = address();
    currentInput = treeKey === null && linked.side === "inputs" ? linked.id : null;
    treeKey = key;
    await buildTree();
    if (currentInput) return showInput(currentInput, linked.view);
  }

  if (currentInput) return showInput(currentInput, $("view").value);

  $("pick").hidden = !runs.length;
  $("toolbar").hidden = true;
  Plotly.purge($("figure"));
  $("figure").style.minHeight = "";
}

async function buildTree() {
  const state = await api(`/api/inputs?${query({ run: runs })}`);
  const note = ({ text, warning }) => Object.assign(document.createElement("p"), { textContent: text, className: warning ? "warning" : "" });
  $("notes").replaceChildren(...state.notes.map(note));

  if (state.message) {
    $("tree").replaceChildren(Object.assign(document.createElement("p"), { className: "hint", textContent: state.message }));
    return;
  }

  $("tree").replaceChildren(rowList(state.roots));
}

function rowList(rows) {
  const list = document.createElement("ul");
  list.append(...rows.map(rowItem));
  return list;
}

// a row unfolds when it holds more rows, and draws its input when it is a leaf or an expression
function rowItem(row) {
  const item = document.createElement("li");
  const line = Object.assign(document.createElement("div"), { className: "row" });
  const toggle = Object.assign(document.createElement("button"), { className: "toggle", textContent: row.expandable ? "▸" : "", tabIndex: -1 });
  const label = Object.assign(document.createElement("button"), { className: "label", title: row.id });
  label.dataset.id = row.id;
  label.append(Object.assign(document.createElement("span"), { textContent: row.label }));

  if (row.node_type && row.kind !== "node") label.append(Object.assign(document.createElement("small"), { className: "tag", textContent: row.node_type }));
  if (row.preview) label.append(Object.assign(document.createElement("small"), { textContent: row.preview }));

  const unfold = async () => {
    let children = item.querySelector(":scope > ul");

    if (!children) {
      try {
        children = rowList(await api(`/api/inputs/children?${query({ run: runs, id: row.id })}`));
      } catch (error) {
        $("message").textContent = error.message;
        return;
      }

      children.hidden = true;
      item.append(children);
    }

    children.hidden = !children.hidden;
    toggle.textContent = children.hidden ? "▸" : "▾";
  };

  // an expression does both: its arrow unfolds its calculators, its name draws its value
  toggle.onclick = () => row.expandable && unfold();
  label.onclick = () => (row.expandable && !row.plottable ? unfold() : showInput(row.id));
  line.append(toggle, label);
  item.append(line);
  return item;
}

async function showInput(id, view = null) {
  const request = ++inputRequests;
  currentInput = id;

  for (const button of $("tree").querySelectorAll("button.label")) button.classList.toggle("active", button.dataset.id === id);

  let figure;

  try {
    figure = await api(`/api/inputs/figure?${query({ run: runs, id, view })}`);
  } catch (error) {
    $("message").textContent = error.message;
    return;
  }

  if (request !== inputRequests || side !== "inputs") return; // only the latest request is drawn
  const meta = figure.layout.meta;
  history.replaceState(null, "", `#inputs?${new URLSearchParams({ id, view: meta.view })}`);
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
  figure.layout.uirevision = JSON.stringify([id, meta.view]);
  tableColors(figure.data);
  const params = query({ run: runs, id });
  const filename = id.replaceAll(/[/:]/g, "_");
  const config = {
    displaylogo: false, toImageButtonOptions: { filename, scale: 2 },
    modeBarButtons: modebarButtons(filename, params, figure.layout, () => showInput(id, meta.view), `/api/inputs/table.csv?${params}`),
  };
  await Plotly.react($("figure"), figure.data, figure.layout, config);
  $("figure").removeAllListeners("plotly_click");
}

function redrawInput() {
  if (currentInput && runs.length) showInput(currentInput, $("view").value);
}

// a table in the page's colours, bright or dark
function tableColors(traces) {
  const [fg, surface, line, tint] = ["--fg", "--surface", "--line", "--tint"].map(pageColor);

  for (const trace of traces.filter((t) => t.type === "table")) {
    trace.header = { ...trace.header, fill: { color: tint }, line: { color: line }, font: { color: fg } };
    trace.cells = { ...trace.cells, fill: { color: surface }, line: { color: line }, font: { color: fg } };
  }
}
