# The plot catalogue: `plots.yaml`

[`plots.yaml`](../lantern/plots.yaml) lists every plot Lantern shows: which
series of the results it draws, how, and in which panels. Lantern reads it from
the folder it is started in, or, if there is none, from the home folder, so a
study can carry its own catalogue over a general one. With neither it reads
the one it ships with, [`lantern/plots.yaml`](../lantern/plots.yaml), and
`lantern --init` writes a copy of that into the current folder, to edit. A
file in either folder replaces the shipped catalogue whole, so it does not
gain the plots a new version of Lantern adds; Lantern prints at start which
file it reads.

Display names, colours and order of the series are in
[`lantern/labels.yaml`](../lantern/labels.yaml) and the colours in
[`lantern/theme.yaml`](../lantern/theme.yaml), both part of the package;
`plots.yaml` can override their entries, see
[Labels and theme](#labels-and-theme). A change takes effect on the next start
or Refresh.

## The results

A Navigate results file is a table with these columns:

| Column | Meaning |
|---|---|
| `kind` | what the row is about: `global`, `fleet`, `vessel`, `producer`, `plant`, `port`, `regulation`, ... |
| `node` | the name of that fleet, plant, port, ...; empty for `global` |
| `attribute` | the quantity, such as `consumed_energy` or `newbuilds` |
| `key1`, `key2` | what the attribute is further split by, such as a fuel type; empty for a quantity without split |
| `date` | the time step |
| `value` | the number |

A plot names its data as **series** `kind.attribute`, for example
`fleet.newbuilds`: every node of that kind, every key. The file's metadata
gives each attribute a unit.

## Layout of the file

```yaml
main:                        # section
  fuel_consumed:             # entry; the plot id is main_fuel_consumed
    title: Fuel consumed
    variants: [lines, stack]
    draw: stack
    label: shore_power
    series:
      - global.consumed_energy
      - global.shore_power_energy
```

Sections such as `main`, `fuel`, `engine` or `fleet` are free names: the key,
capitalised, is the heading in the page's list, and a new section is a new
key with its entries under it. Sections and entries come in the order
written; nothing in Lantern depends on their names. An entry's
id is `<section>_<entry>`; it is what the page asks the server for, so renaming
an entry only changes the id. An entry holds the plot keys and, for a plot
drawn one way, the layer keys directly. A plot whose series are drawn in
different ways, such as a value and its limit, lists its layers:

```yaml
  speed:
    title: Fleet speed
    panels: node
    layers:
      - series: [fleet.minimum_speed, fleet.maximum_speed]
        draw: band
        label: speed_limits
      - series: fleet.actual_speed
        split_by: attribute
```

## Plot keys

| Key | Values | Meaning |
|---|---|---|
| `title` | text | heading of the plot. Required. |
| `unit` | text | y-axis unit. Default: the file's unit of the first series. Give it when `scale`, `cumulative`, `per_gj` or `per` changes the unit. `{currency}` in it is the currency of the first series, `EUR` of `EUR/t`; quote such a unit, as `"{currency}/GJ"`. |
| `panels` | `node`, `attribute`, `key1`, `key2`, `fleet` | one panel per value of this column, titled by its label; `fleet` see [Fleets](#fleets) |
| `select_view` | `node`, `attribute`, `key1`, `key2`, `fleet` | one view per value of this column, chosen in the select of the toolbar; the plot shows one at a time |
| `y_axis` | `zero` (default), `fit` | whether the y axis starts at zero or fits the data; `fit` for values around zero or a narrow range |
| `variants` | `[lines, stack]` | for a stack, the ways it is listed, in this order. See [Variants](#variants). |
| `layers` | list | the layers, each with the layer keys below |

A plot of one panel and one view leaves `panels` and `select_view` out.

## Layer keys

| Key | Values | Meaning |
|---|---|---|
| `series` | `kind.attribute` or a list | the data. Required. |
| `draw` | `line` (default), `stack`, `area`, `band` | lines; areas stacked on each other; an area between zero and the line; a band between two series. See [Bands](#bands). |
| `split_by` | `key1` (default), `key2`, `node`, `attribute`, `fleet` | the column that tells the series apart; its value is the label of each |
| `total` | `true` | sum all rows of the layer into one series. Excludes `split_by`. |
| `label` | a label | label of the total, or of rows without a `split_by` value. Default: the attribute for a total, `total` for the rows. |
| `scale` | number | the values are multiplied by it: `100` for a share as a percentage, `-1` to draw below zero |
| `line` | `dash`, `dot`, `dashdot` | dashed line, for a target, limit or bound; default solid |
| `cumulative` | `true` | sum a rate over the time steps up to each date, as Navigate's CUMULATIVE report does; set `unit` |
| `per_gj` | `true` | divide a per-ton value by the heating value of its fuel, GJ/t: the fuel in `key1`, or a plant's own fuel; set `unit` |
| `per` | `kind.attribute` | divide by that series of the run at each date, such as `fleet.cargo_miles` for a cost per cargo-mile. See [Per](#per). Excludes `cumulative`; set `unit`. |
| `cap` | `kind.attribute` | draw each value up to that series at its date, no higher. See [Cap and floor](#cap-and-floor). |
| `floor` | `kind.attribute` | draw each value down to that series at its date, no lower |

Within a layer, the rows that share a label (and panel and view) are summed to
one value per date, so `series: fleet.newbuilds` with `split_by: key1` gives
one line per fuel type, summed over the fleets. A date where no row has a value
is left out and the line breaks there.

### Per

`per` divides each line by the sum of the other series at the same date, so
`global.expenses` per `fleet.cargo_miles` is the expenses per cargo-mile of
all fleets. Where the lines, panels or views are split by `node`, and the
series are of the divisor's kind, each node is divided by its own: with
`panels: node`, `fleet.expenses` per `fleet.cargo_miles` is a fleet's cost per
cargo-mile. Split by `key1` or `key2`, the same holds for a key the divisor
has. Every line split otherwise shares the divisor, so a stack adds up to the
total per the divisor. A date the divisor has no value for, or zero, is left
out. In a Horizon study the median and band are each divided by the divisor in
that summary run, not the median of the ratio over the samples.

### Bands

A `draw: band` layer has two series, its lower edge and its upper edge, and
fills between them in its label's colour: a range, such as a speed between
its limits. The rows of each series are summed as a line's are, and a date
where either edge has no value is left out, and a band that has no width at
any date. Its label is its `label` key, or,
split, the value of its `split_by` column; `split_by: attribute` would split
the edges apart and stops Lantern. The figure shows the band in the legend
once and gives the edges in the hover; the CSV has them as `low` and `high`.
A band has no median or percentiles in a Horizon study, and as with a stack
its colour tells what it is, so runs get a column of panels each instead of
sharing one.

```yaml
      - series: [fleet.minimum_speed, fleet.maximum_speed]
        draw: band
        label: speed_limits
```

### Fleets

`fleet` as `panels`, `select_view` or `split_by` groups vessels by their
fleet: a vessel's row has the fleet that `fleet.existing_vessels` lists it
under, a fleet's row its own node, and the rows of other kinds none, so they
show in no view or panel. A vessel a run never had in service has no
`existing_vessels`, so no fleet. The vessels' speed, one fleet at a time,
within the fleet's limits:

```yaml
  speed_per_vessel:
    title: Vessel speed
    select_view: fleet
    layers:
      - series: [fleet.minimum_speed, fleet.maximum_speed]
        draw: band
        label: speed_limits
      - series: vessel.actual_speed
        split_by: node
```

### Cap and floor

`cap` draws a layer's values no higher than another series, `floor` no lower:
the value at each date against the series of the run at that date, summed
over the view and panel, and scaled, divided and accumulated as the layer's
own series are. A date the series has no value for is left out, and a line
without any. A compliance up to its threshold, and the part above it as a
band from the threshold:

```yaml
    layers:
      - series: regulation.shared_compliance
        draw: area
        total: true
        label: compliant
        cap: regulation.shared_threshold
      - series: [regulation.shared_threshold, regulation.shared_compliance]
        draw: band
        total: true
        label: non_compliant
        floor: regulation.shared_threshold
```

## Labels

A label is the identity of a series: the value of its `split_by` column, or
the `label` key. The page shows it as the display name from `labels.yaml`,
draws it in the colour given there, and stacks and orders panels in the order
the labels are listed there. A label not listed is shown as written, in the
next palette colour, after the listed ones. So `label: shore_power` in the
example above gives the shore power rows, which have no fuel type, the name,
colour and place of the `shore_power` label.

## Runs

`customize_runs`, a top-level key of `plots.yaml` that is not a section, gives a
run a display name and a colour by its name: the run within a compiled file,
or the file name of a plain one. An entry is the display name, or a mapping
of `name` and `color`, as in `labels.yaml`; the colour is a colour name of the
theme or a hex value:

```yaml
customize_runs:
  no_regulation: No regulation
  strong_regulation: {name: Strong regulation, color: "#447a7a"}
```

The display name is used in the sidebar, the legend and the panel titles; a
run not listed is shown as named. Runs compared in one panel are told apart
by colour, a listed one by its own, the others in turn from the palette, so a
scenario that appears in every study keeps its colour while the others vary.
A selected run's colour highlights its button in the sidebar. The lines take
the run colours only when runs are overlaid; a single run, or runs tiled in
columns, keep the label colours of `labels.yaml`.

## Labels and theme

Two more top-level keys of `plots.yaml` are not sections. `labels` overrides
entries of the package's `labels.yaml` by label, in the same form, and adds
labels it does not have, after its own; `theme` overrides entries of the
package's `theme.yaml`: `swatches` by colour name, and `palette` and `font`
as a whole. The font is the figures' text, `family`, `size`, `weight` and
`color` as Plotly takes them; the weight is a number, 300 for light. Both keys
are empty in the `plots.yaml` Lantern ships with, with the examples commented
out:

```yaml
labels:
  OIL: {name: Crude oil, color: black_8}
  my_fleet: My fleet
theme:
  swatches: {accent: "#447a7a"}
  palette: [accent, blue_7, yellow_5]
  font: {family: Arial, size: 14, weight: 300}
```

A colour name is one of the theme's: the Center's palettes `black`, `red`,
`orange`, `peach`, `yellow`, `green`, `blue` and `purple` in shades `0`
(lightest) to `8` (darkest), such as `blue_5`, or one `swatches` adds.

## Variants

A `draw: stack` plot with `variants: [lines, stack]` is listed twice: first as
lines, one panel per label with the stack's `panels` moved to `select_view`,
then as the stack, titled "<title> (Stacked)" with id `<id>_stacked`. The
lines show how each series develops; the stack shows the total and the
shares. Without `variants` the stack is listed once, as written. `variants`
on a plot without a stack layer is an error.

## Panels and views

`panels` lays the plot out as a grid of panels with a shared y axis.
`select_view` keeps the plot to one node, fuel or attribute at a time, chosen
in the toolbar. Both accept the same columns, so `panels: key1` with
`select_view: node` shows one port at a time, a panel per fuel, and
`panels: node` with `select_view: fleet` one fleet at a time, a panel per
vessel.

## Rules of thumb

- A series a run does not have is left out, so a plot can name series some
  results files lack.
- A missing value, such as a limit without bound, is not drawn.
- Text that YAML reads as another type must be quoted: `"%"`, `"no"`, `"on"`,
  `"2030"`. Lantern stops at the line otherwise and says so.
- Unknown keys, `total` together with `split_by`, a `y_axis` other than `zero`
  or `fit`, malformed `variants`, and a band without two series or split by
  `attribute` stop Lantern at start with the plot's id.
- A colour that is neither a colour name of the theme nor a hex value, `#rgb`
  or `#rrggbb`, stops Lantern at start with the label or run.
- Keep an entry to what the title says. A quantity against its limit is one
  plot of two layers; two unrelated quantities are two plots.

## Recipes

One line per fuel type, summed over the fleets, plus the stack:

```yaml
  installed_power:
    title: Installed power
    variants: [lines, stack]
    draw: stack
    series: global.installed_power
```

A value against its constraint, a panel per feed, one producer at a time:

```yaml
  feed_consumption:
    title: Feed consumption
    panels: key1
    select_view: node
    layers:
      - series: producer.feed_mass
        total: true
      - series: producer.feed_constraint
        total: true
        line: dash
```

Additions above and removals below zero:

```yaml
  changes:
    title: Newbuilds and scrapping
    unit: vessels/year
    panels: node
    y_axis: fit
    variants: [lines, stack]
    layers:
      - series: fleet.scrap
        draw: stack
        scale: -1
      - series: fleet.newbuilds
        draw: stack
```

A cost per GJ from a per-ton price, one port at a time:

```yaml
  bunker_price:
    title: Bunker price
    unit: "{currency}/GJ"
    select_view: node
    per_gj: true
    series: port.bunker_price
```

What the ships paid per tonne-kilometre, of a fleet whose cargo is in tonnes
and its miles nautical, 1/1.852 (km per nautical mile) times 1000:

```yaml
  expenses_per_work:
    title: What the ships paid per transport work
    unit: "{currency} per 1000 t-km"
    draw: stack
    split_by: attribute
    per: fleet.cargo_miles
    scale: 539.96
    series: [global.vessel_expenses, global.total_fuel_expenses, global.levy_expenses]
```
