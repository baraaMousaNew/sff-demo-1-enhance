# UI Theme Guide — Clinical Light

This is the standard look for every screen and dialog in the desktop app. Everything it describes is implemented in
[`gui/theme.py`](../gui/theme.py). When you add a tab or dialog, use the tokens and helpers from that file. Don't invent new colours.

![Batch tab — the reference layout](images/theme-batch-reference.png)

---

## 1. Principles

| Principle | What it means in practice |
|-----------|---------------------------|
| **Light and calm** | Light grey page, white cards, thin grey borders. No dark panels. |
| **One accent** | Deep teal is the only brand colour. Use it for the main action, the selected tab and focus. |
| **Colour means status** | Green = pass/ok, red = fail/danger/Production, amber = warning. Never use them for decoration. |
| **One main action per screen** | Each screen or dialog gets exactly one teal (`primary`) button. Everything else is secondary or ghost. |
| **Group in cards** | Every section is a titled white card. Gap between cards is 14px. |
| **Safety is visible** | Dangerous targets (Production) turn red and ask for confirmation before running. |

---

## 2. Colour tokens

All colours live in `COLORS` as `(light, dark)` tuples. The app runs in Light mode; the dark values are there in case dark mode is turned on later.

| Token | Light | Use |
|-------|-------|-----|
| `bg_main` | `#eef1f4` | Window / page background |
| `bg_card` | `#ffffff` | Cards, panels, dialogs content |
| `bg_head` | `#f1f4f7` | Table headings, hovered rows, subtle fills |
| `bg_field` | `#f6f8fa` | Entries, textboxes, code panels, even table rows |
| `line` | `#d6dce3` | Borders and separators |
| `text` | `#18222d` | Body text |
| `text_sub` | `#5f6c7b` | Labels, hints, secondary text |
| `text_faint` | `#8a96a3` | Disabled text, placeholders |
| `primary` / `primary_hover` | `#0b6e87` / `#08566a` | Main action, selected tab, focus |
| `primary_soft` | `#e3f1f5` | Selection, highlighted rows |
| `on_primary` | `#ffffff` | Text on teal |
| `success` (+`_hover`, `_soft`) | `#1f8a4c` | Pass / OK |
| `danger` (+`_hover`, `_soft`) | `#c62f2f` | Fail, destructive actions, Production |
| `warning` (+`_hover`, `_soft`) | `#a85f00` | Warnings |
| `info` | `#0b6e87` | Neutral status messages |
| `code_tag` / `code_attr` / `code_value` / `code_comment` | `#0b5cad` / `#8a3ffc` / `#1f8a4c` / `#8a96a3` | XML syntax highlighting |

`text_dim` is an old alias of `text_sub`, kept so existing imports don't break. Use `text_sub` in new code.

### CTk widgets vs plain tk/ttk widgets

```python
# CustomTkinter widgets take the tuple directly
ctk.CTkLabel(parent, text="Ready", text_color=COLORS["success"])

# Plain tk / ttk widgets need ONE colour, so use c()
tree.tag_configure("failed", foreground=c("danger"))
text.tag_config("xml_tag", foreground=c("code_tag"))
```

Passing a tuple to a plain tk widget crashes with `invalid color name "#.. #.."`.

---

## 3. Typography

Segoe UI for the interface, Consolas for code and XML.

| Key | Font | Use |
|-----|------|-----|
| `title` | Segoe UI Semibold 22 | Rare, very large headings |
| `header` | Segoe UI Semibold 18 | Page title (`page_header`) |
| `sub_header` | Segoe UI Semibold 14 | Card titles, nav brand |
| `main` / `main_bold` | Segoe UI 13 / Semibold 13 | Body text, inputs |
| `button` | Segoe UI Semibold 13 | Buttons (set automatically by `btn_style`) |
| `small` / `small_bold` | Segoe UI 12 / Semibold 12 | Descriptions, hints, key-value summaries |
| `label` | Segoe UI Semibold 11 | UPPERCASE section labels inside a card |
| `code` / `code_bold` | Consolas 13 | XML, cURL, responses |

Plain tk widgets (`tk.Text`, `tk.Listbox`, Treeview) render larger than CTk at the same point size, so they use **10pt**.
`style_text_widget()` and `apply_styles()` already handle this.

---

## 4. Shape and spacing

| Item | Value |
|------|-------|
| Card corner radius | `RADIUS = 8` |
| Buttons, entries, textboxes | radius 6 |
| Card border | 1px `line` |
| Card inner padding | `padx=18`; title `pady=(14, 8)`; last row bottom ~14 |
| Gap between cards | `pady=(0, 14)` |
| Page padding | 16px sides, 12px top/bottom (set by the nav) |
| Right-hand Run panel | 340px wide |
| Table row height | 28px |

---

## 5. Buttons

Create buttons with `button(parent, text, command, variant)` or `ctk.CTkButton(..., **btn_style(variant))`.

| Variant | Looks like | Use for |
|---------|-----------|---------|
| `primary` | Solid teal, white text | **The one** main action: Run, Send, Start, Create, OK |
| `secondary` | White, grey border | Normal actions: Browse, Load, Clear, Copy, Cancel |
| `ghost` | Teal text, no fill | Low emphasis: links, pagination, report shortcuts |
| `danger` | Solid red | Destructive and irreversible: Delete |
| `danger_outline` | White, red border and text | Stop, Remove, Disconnect |
| `success` | Solid green | Explicit "pass/OK" confirmation (rare) |
| `warning` | Solid amber | Caution actions (rare) |

Don't pass `fg_color` / `hover_color` / `text_color` alongside a variant unless you are deliberately overriding it.

---

## 6. Building blocks

```python
from .theme import (FONTS, COLORS, c, button, btn_style, card, card_title, section_label,
                    muted, page_header, Segmented, themed_tabview, tag_rows, style_text_widget)
```

| Helper | What it gives you |
|--------|-------------------|
| `page_header(parent, title, description, wraplength=900)` | Page title and muted description at the top of a tab |
| `card(parent)` | White bordered panel (radius 8): the basic grouping block |
| `card_title(card, "Title", "optional subtitle")` | Bold card heading with optional muted text next to it |
| `section_label(parent, "Assertions")` | Small UPPERCASE label to split a card into groups |
| `muted(parent, text)` | Secondary text label |
| `Segmented(parent, var, [(value, label), ...], command=None, danger_values=())` | Segmented control bound to an existing tk variable. Use it instead of radio-button groups. Values in `danger_values` turn the selected segment red. `.configure(state="disabled")` works |
| `themed_tabview(parent)` | `CTkTabview` with a solid teal selected tab and white text |
| `tag_rows(tree)` | Treeview row tags: `passed`, `failed`, `warning`, `muted`, `odd`, `even` |
| `style_text_widget(widget, mono=True, size=10)` | Restyles a plain `tk.Text` / `tk.Listbox` to match the theme |

Use `CTkSwitch` to turn optional features on and off (Parallel, Login, Disposition), and `CTkCheckBox` for lists of options (assertion types).

### Standard card

```python
target = card(left)
target.pack(fill="x", pady=(0, 14))
card_title(target, "Target", "where requests are sent").pack(fill="x", padx=18, pady=(14, 8))

section_label(target, "Environment").pack(fill="x", padx=18)
Segmented(target, self.env_var,
          [("pte", "PTE"), ("production", "Production")],
          danger_values=("production",)).pack(anchor="w", padx=18, pady=(4, 14))
```

---

## 7. Page layouts

### Navigation
`gui/main_window.py` → `NavTabs`. It is a white header bar with the "SOAP Test Tool" brand on the left and text tabs with a 3px teal underline under the open tab. To add a tab, append `(internal name, short label)` to `TABS` and construct the tab class in `create_tabs`.
The internal name is what `tabview.set()` / `tabview.get()` use.

### Run-style tabs (Batch, Assertion, E2E Flows)

```
┌ page_header ─────────────────────────────┐ ┌ Run ────────────────┐
│ Card: Workbook / input                   │ │ key–value summary   │
│ Card: Target                             │ │ Production warning  │
│ Card: Execution & options                │ │ [   Run (primary) ] │
│ Card: Preview (table)                    │ │ [ Stop (danger_o) ] │
│   (left column scrolls)                  │ │ progress + status   │
│                                          │ ├ Reports ────────────┤
│                                          │ │ ghost links         │
└──────────────────────────────────────────┘ └─────────────────────┘
```

- Left: `CTkScrollableFrame(fg_color="transparent")` holding the page header and the cards.
- Right: fixed 340px column that is always visible. The **Run summary** restates what will happen (file, sheet, target, mode) before the user presses Run. Keep it updated through variable traces.

### Tool tabs (Manual, Encoder, Validator, cURL, Database, Help)
A page header followed by cards, with input on the left and output on the right when the tab has both. Code and XML panels use `bg_field` with Consolas, and are never dark.

![Manual tab](images/theme-manual-reference.png)

### Dialogs (`CTkToplevel`)
- The background is `bg_main` automatically. Group content in cards where it helps.
- There is one `primary` button (OK / Start / Create), and Cancel is `secondary`.
- Tooltips use dark `text` background with white text.
- For alerts, confirmations and text prompts, don't use `tkinter.messagebox` / `simpledialog`. Those are native Windows dialogs and ignore the theme.
  Use `gui/dialogs.py` instead. It has the same function names and arguments: `from . import dialogs as messagebox, dialogs as simpledialog`.
  It is also safe to call from a worker thread.
- Dropdowns (`CTkOptionMenu`, `CTkComboBox`) open a themed list (`gui/dropdown.py`), which `setup_app_config()` installs. No per-widget code is needed.

---

## 8. Status and safety patterns

| Situation | Treatment |
|-----------|-----------|
| Passed row / message | `success` text (`tag_rows` → `passed`) |
| Failed row / error | `danger` text (`failed`) |
| Warning | `warning` text |
| Production selected | Segment turns red (`danger_values`), Run summary shows a red warning, and Run asks for confirmation (`askyesno`) |
| Disabled controls | `text_faint`, done automatically through the theme overrides |
| Tables | Alternating `odd`/`even` rows, `primary_soft` selection, `bg_head` headings |

---

## 9. App setup

`main.py` must call these in this order:

```python
setup_app_config()        # BEFORE creating the root: Light mode + CTk theme overrides
root = ctk.CTk()
apply_styles(root)        # AFTER the root: ttk Treeview / scrollbar styles
```

`setup_app_config()` patches `ctk.ThemeManager.theme`, so CTk widgets created anywhere (frames, entries, checkboxes, switches, comboboxes, textboxes, …) are themed by default with no extra arguments.

---

## 10. Checklist for new or changed screens

- [ ] No hard-coded colour literals. Only `COLORS[...]` / `c(...)` / `"transparent"`. Check with:
  `grep -nE '"#[0-9a-fA-F]{3,6}"|"(gray|grey|cyan|red|green|orange|white|black|blue|yellow)[0-9]*"' gui/<file>.py`
- [ ] Starts with a `page_header`, and sections are `card`s with a `card_title`.
- [ ] Exactly one `primary` button per screen or dialog.
- [ ] Radio groups bound to a variable use `Segmented`.
- [ ] Plain tk widgets use `c()` and 10pt fonts (or `style_text_widget`).
- [ ] Tables call `tag_rows(tree)`, and don't apply their own dark ttk styles.
- [ ] Anything that targets Production is red and asks for confirmation.
- [ ] Looks right at 1600×1000 and still usable on a smaller window (the left column scrolls).

---

## 11. Known caveats

- `Segmented` and `themed_tabview` recolour the selected segment's text through CustomTkinter internals (`_buttons_dict`, `_segmented_button`). Help heading styling also uses private CTk APIs. They are tested on **CustomTkinter 5.2.2**, so re-check them after upgrading.
- The app is Light only. The dark values in `COLORS` exist but haven't been visually reviewed.
