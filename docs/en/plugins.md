# Plugins: installing and using them

[繁體中文](../plugins.md)

A plugin adds an ability that is installed separately; ReGlyph works without any. There is one so far: the **formula plugin**, which adds formulas of mathematics, physics and chemistry to PDF pages.

## Installing the formula plugin

1. Open the [ReGlyph download page](https://github.com/rudinyu/ReGlyph/releases), find **the version you are using**, and download `ReGlyph-formula-1.0.0.rgplugin` (about 3 MB).
   - The same file is for Windows and macOS.
   - **Do not unpack it.** If the browser named it `.zip`, name it `.rgplugin` again.
2. Open ReGlyph and press **Plugins** in the toolbar.
3. Press **Install…** and choose the file, or drop it on the ReGlyph window.
4. It is done when it says **In use**. There is no need to restart or to be online.

It needs ReGlyph 0.1.34 or later.

## Versions

A plugin has its own version number, in its file name (`ReGlyph-formula-1.0.0.rgplugin` is version 1.0.0) and beside its name under **Plugins**. Before it is installed, the panel shows the version this ReGlyph takes.

Each version of ReGlyph takes only the plugin versions published with it, so download the plugin from **the same version's download page**. Given another version, ReGlyph says which version the file is and which one to take. When a newer plugin comes with a newer ReGlyph, the panel says so: download it and press **Update…**.

| Formula plugin | ReGlyph | Changes |
| --- | --- | --- |
| 1.0.0 | 0.1.34 and later | First version: Formula, LaTeX and Chemistry; a formula in place of a picture; English, Traditional and Simplified Chinese |

The same plugin file is for Windows and macOS; there are no versions by platform.

## Adding a formula

1. Click a blank place on the page, or press **Add text** and click anywhere.
2. Choose the kind and type. The buttons below hold symbols.
3. Check the enlarged preview. The formula as LaTeX stands below it and can be copied.
4. Press **Apply** or Enter; a click elsewhere does not add it.

### Formula (the simple way)

| For | Type |
| --- | --- |
| A fraction | `(a+b)/(c+d)` |
| Powers and indices | `x^2`, `10^-3`, `a_1`, `x^(n+1)` |
| Roots | `sqrt(x+1)`, `root(3)(x)` |
| Sums, integrals, limits | `sum_(n=1)^inf 1/n^2`, `int_0^1 x^2 dx`, `lim_(x->0) sin x/x` |
| Vectors, derivatives | `vec F = m vec a`, `dy/dx`, `(partial u)/(partial t)` |
| Greek letters | `alpha`, `theta`, `Delta`, `omega`, or `π` itself |
| A matrix | `[[a,b],[c,d]]` |
| Words | in quotes: `x = 1 "or" x = 2` |

What belongs together in a fraction, a power or a root goes in brackets, which are not shown.

### LaTeX

LaTeX mathematics such as `\frac{1}{2}mv^2`, also with units, `\pu{9.8 m/s2}`, and chemistry, `\ce{H2O}`.

### Chemistry

The common part of `mhchem`: `2H2 + O2 -> 2H2O`, `N2 + 3H2 <=> 2NH3`, `SO4^2-`, `Cu^2+(aq) + 2e- -> Cu(s)`, `A ->[\Delta] B`, `CaCO3 v`, `CuSO4*5H2O`, `^{227}_{90}Th`.

## A formula in place of a picture

Click the picture, press **Make a formula**, and check the draft: what is raised or lowered is guessed. Only pictures that show a single line can be read; fractions, roots and integrals have to be typed.

## Turning it off, updating, removing

All under **Plugins**. Formulas in PDFs already saved are not affected. In a document being edited or a ReGlyph project they stay in the list of edits but cannot be drawn without the plugin, which saving then reports; installing it again brings them back.

## The layout plugin (Windows only)

`ReGlyph-layout-1.0.0.rgplugin` (about 130 MB) carries the layout model PP-DocLayout_plus-L (Apache-2.0). The macOS app has it built in and needs no plugin: the Plugins panel lists it as Built in, with nothing to install or remove.

What it does: when Rebuild page splits the rest of the page into objects, the model tells photos, charts and seals apart, so that each stays one object. Without it, ReGlyph groups the parts only by how close they are; everything else is the same. Install it like the formula plugin: Install… in the Plugins panel, or drag the file onto the window; do not unzip it. The file is large, and on an old computer the first use waits a few seconds while the model loads. See [ADR 0015](adr/0015-split-into-objects.md).

## When it cannot be installed

| Message | What to do |
| --- | --- |
| this file is not a ReGlyph plugin | Choose the `.rgplugin` file |
| this plugin is made for another version of ReGlyph | Take the one from the page of the version you use |
| this plugin file was changed or damaged | Download it again, and do not unpack it |

## Safety

A plugin is a program, so ReGlyph takes only files that were published with it: each version holds the SHA-256 of the plugins it knows, and checks the file when it is installed and whenever it is loaded. ReGlyph downloads nothing by itself.
