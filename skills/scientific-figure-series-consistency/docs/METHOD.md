# Method and preservation contract

## 1. Input inventory

The CLI discovers files recursively instead of relying on a fixed manifest name.
For every supplied file it records the relative path, size, SHA-256, extension,
kind and parsing status. The inventory then records, per SVG:

- width, height, viewBox and namespace;
- element count and per-tag counts;
- panel groups and panel labels;
- text content, position, family, size, weight and fill;
- solid/non-solid fill and stroke colours;
- stroke widths and dash arrays;
- IDs, classes, marker definitions and asset references;
- a structural/scientific fingerprint.

Manifests that happen to contain a `files` array are only cross-checked; their
filename is not hard-coded. Missing declared files are reported. Required asset
mappings are verified against the actual SVG references in the declared figure;
a file that merely exists on disk is not reported as used. Input symlinks,
DTD/ENTITY declarations, scripts, event handlers, unsafe schemes and network or
absolute CSS `url(...)` references are rejected. Safe relative CSS resources are
confined to the input root, hashed, copied and rewritten with provenance; data URIs
are decoded only to record media type, byte count and SHA-256, then preserved.

## 2. Candidate style inference

Style inputs are accepted from the case field or from a JSON object that looks
like a style document. Common spellings are supported: `palette`/`colors`/`roles`,
`typography`/`font_family`/`font_sizes`, `strokes`/`stroke_widths`,
`panel_labels`, `role_map`, `export`, `assets`, `reference_figure`. Unknown keys
are recorded as unsupported rather than silently applied.

### Reference figure

1. An explicit case/style `reference_figure` if it resolves.
2. Otherwise the figure with the most elements, then most text, then lexical path.

### Semantic roles

Role resolution order:

1. `data-role`, `data-semantic-role`, `data-category`, `data-object-role`;
2. an asset-map role matched by `data-asset`/`data-object`/href;
3. an organiser selector in `role_map` (`#id`, `.class`, `[attr=value]`, `text=...`);
4. `role-*`/`is-*`/`semantic-*` classes, class tokens or ID tokens matching a
   known role vocabulary;
5. supplied terminology (`terms.csv`/JSON) matched to `aria-label`, `data-label`
   or `<title>`;
6. the nearest ancestor role, unless the element declares its own role.

Role vocabulary comes from organiser palettes, terms and asset maps; it is not a
free-form guess from arbitrary English words.

### Colour selection

- Explicit organiser fill/stroke colours win and are checked for contradictions.
- Otherwise the reference figure's most frequent colour for that role wins.
- Otherwise the pooled series mode wins.
- Source values and observed figures are retained in the style spec.
- Two roles resolving to the same fill are not merged. They are recorded in
  `ambiguities` and, unless the organiser explicitly allows shared colours, in
  `manual_review`.
- Fills use fill canonical values; strokes use stroke canonical values. Alpha is
  preserved per element. `currentColor` is normalized through `color`; gradients,
  `none` and patterns are not flattened and remain an explicit partial/review item.
- An explicit `<use>` role propagates to its exact internal fragment. A mapped
  external SVG asset receives the same role at its document root and subtree.
- Near-black stroke/text variants can be consolidated to one neutral token.
  Chromatic semantic fills are never globally replaced.

### Typography

- The canonical family is the organiser family or the declared reference family;
  reference observations take precedence over the pooled series mode.
- Absolute source sizes (`pt`, `pc`, `mm`, `cm`, `in`, `q`, `px`) are converted to
  px and mapped to explicit organiser tokens when supplied. Relative units are
  preserved and reported.
- Distinct source sizes are clustered and mapped to an injective size scale.
  If two distinct sizes would collapse inside one figure, one is reassigned to the
  next nearest token; if no token remains, the source value is preserved and
  reported for review.
- Weight synonyms (`normal`/`bold`) are canonicalized to numeric weights; italic
  is preserved.
- Letter spacing is unified only as a declared typography token.

### Strokes, dashes, markers

- Positive widths are clustered (relative tolerance) and mapped to tokens; the
  width hierarchy is protected by the same injective rule.
- Dash arrays keep solid vs dashed; distinct patterns are canonicalized by role
  and by a structural signature (`tag|id|class|role|per-tag index`) so the same
  line type unifies across figures without swapping two different dash semantics.
- Marker definitions keep their shape, size, refX/refY and units. Paint referenced
  by markers is normalized through roles; marker geometry is not moved.
- Unit-bearing widths are preserved and flagged.

## 3. Frozen style spec

`freeze` writes the style spec with:

- `schema_version`, `style_id`, `version`, `frozen: true`;
- the selected reference figure and reason;
- per-role source values, frozen fill/stroke, confidence, observed figures and
  element usage;
- typography maps, stroke/dash maps, marker policy and panel-label rules;
- export/preview settings, layout freeze declaration;
- `ambiguities`, `manual_review`, provenance and `frozen_spec_sha256`.

Normalization reads this spec. `run` writes `style_spec.json` with the same frozen
content plus per-figure `applications` records. The frozen hash covers the spec
without the mutable application log, so reuse can be verified.

## 4. Normalization

The rewrite is deterministic and in-place:

1. role fill/stroke (including inherited paint made explicit on the role element);
2. neutral stroke/text consolidation;
3. stroke width/dash/linecap/linejoin tokens;
4. font family/size/weight/letter spacing;
5. panel-label case/format/typography;
6. root `data-style-*` attributes only.

No element is inserted, deleted, reordered or re-parented. `set_property` updates
an existing inline declaration in place, otherwise adds an inline declaration when
a stylesheet rule would win, otherwise writes a presentation attribute. This keeps
simple `<style>` rules and `style="..."` inheritance working without editing path
data.

## 5. Protected fingerprints

Before and after normalization the following are hashed:

- **structure**: ordered tag/ID/class/path-index sequence, element count, tag counts;
- **geometry**: `d`, `points`, `transform`, viewBox, `preserveAspectRatio`, x/y/
  width/height/cx/cy/r/rx/ry/x1/y1/x2/y2, pathLength, gradient/pattern transforms,
  marker geometry, clip/mask/filter, text anchor, writing mode, role/asset
  attributes;
- **text**: non-panel text and tails (panel labels are excluded and checked against
  the original labels instead);
- **assets**: href values and fragments in the inventory; output correspondence is
  verified by target hash and by the logged source→output application record.

A style-only run must keep structure, geometry, text and tag counts identical. If
not, normalization raises and the run is reported `failed` rather than shipping a
changed scientific figure. Output href path flattening is permitted only when the
referenced target hash and fragment are recorded; validation compares the
source→output correspondence, not the literal path string.

## 6. Export and rendering

- Output SVGs are UTF-8 text with the original namespace, viewBox and element order.
- Preview dimensions come from width/height or viewBox and the declared preview
  scale. A CLI flag cannot disable previews required by the case/style contract.
- PNG dimensions are measured from IHDR. Common 8-bit non-interlaced PNGs are
  decoded to check pixel diversity, non-transparent fraction, luminance range and
  content bounds; commands, versions, return codes, sizes and hashes are logged.
- Missing renderer or failed render -> SVGs remain valid, status `partial`, no
  fabricated image.

## 7. Evidence

`evidence/inventory.json`, `normalization_report.json`, `change_log.json`,
`asset_resolution.json`, `style_freeze.json`, `rendering_report.json` and
`validation_report.json` record input hashes, per-element before/after values,
asset resolution, protected fingerprints, rendering measurements, warnings and
unsupported features. `result.json` references these real files and never claims
an artifact that does not exist.
