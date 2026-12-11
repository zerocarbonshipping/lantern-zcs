let syncedY = false;
// the figure the modebar's buttons act on: its file name, the address of its CSV and how to draw it again
let modebarTarget = { id: "", csvUrl: "", redraw: () => {} };

const syncIcon = { width: 16, height: 16, transform: "matrix(1 0 0 1 0 0)", path: "M1 2h14v1.5H1zM2.5 5.5h4v9h-4zM9.5 5.5h4v9h-4z" };

// the buttons are made once: Plotly starts a figure over, its zoom or turn lost, when a redraw brings new ones
const svgButton = {
  name: "Download plot as SVG", icon: Plotly.Icons.camera,
  click: (gd) => Plotly.downloadImage(gd, { format: "svg", filename: modebarTarget.id }),
};
const csvButton = {
  name: "Download data as CSV", icon: Plotly.Icons.disk,
  click: () => window.location.assign(modebarTarget.csvUrl),
};
const syncButton = (name) => ({ name, icon: syncIcon, click: () => { syncedY = !syncedY; modebarTarget.redraw(); } });
const syncButtons = { true: syncButton("Give each panel its own y axis"), false: syncButton("Share one y axis across the panels") };

const yAxes = (layout) => Object.keys(layout).filter((key) => /^yaxis\d*$/.test(key));

// csvUrl is the table's download; a plot's by default
function modebarButtons(id, params, layout, redraw, csvUrl = `/api/plots/${encodeURIComponent(id)}.csv?${params}`) {
  modebarTarget = { id, csvUrl, redraw };
  // a figure in 3D, a Surface's, turns and zooms by its own buttons
  const zoom = layout.scene
    ? ["orbitRotation", "tableRotation", "zoom3d", "pan3d", "resetCameraLastSave3d"]
    : ["zoom2d", "pan2d", "zoomIn2d", "zoomOut2d", "autoScale2d", "resetScale2d"];
  // runs side by side may share an axis already, and an axis matching one that matches another breaks Plotly
  const own = yAxes(layout).filter((axis) => !layout[axis].matches);

  if (own.length < 2) return [["toImage", svgButton, csvButton], zoom];

  if (syncedY) {
    for (const axis of yAxes(layout)) if (axis !== own[0]) layout[axis].matches = own[0].replace("axis", "");
  }

  return [["toImage", svgButton, csvButton, syncButtons[syncedY]], zoom];
}
