# Recipe Costing — what a batch costs (B4.3)

Status: **plan v1, approved by Stephen 2026-11-02. Slice 0 is closed (tables live, 0 rows); Slice 1
is shipped (PR #171, 2026-11-05). Slice 2 is shipped (PR #181, 2026-11-08). Slice 3 is shipped (PR #187, 2026-11-16; Stephen's phone check passed 2026-11-19). Slice 4 is shipped (PR #200, 2026-11-23; Stephen's phone check passed 2026-11-23). **Slice 5 was split into 5a / 5b by Stephen, 2026-11-23**; 5a is shipped (PR #202, 2026-11-23; Stephen's phone check passed 2026-11-24, Makes 18 qt saved on Bacon Shallot Gastrique). 5b is shipped (PR #203, `b0e6e9a`, 2026-12-08; Stephen's phone check passed the same day). Slice 6 is shipped (PR #209, `c317bda`, 2026-12-29; Stephen's phone check passed the same day). Slice 7 is built (2026-12-30, branch `recipe-costing-slice7`) and merges after December's inventory count closes. Slice 7b (Download) is next.** It is built in a separate window: this plan is owned by the planning window, the build window
records each slice "as built" here, and any change to the design goes back to the planner. Every
decision in "Decisions" was Stephen's, in the interview that produced this document. The design
choices made without asking are listed under "Decided in planning, not asked" so they can be
overruled. **Updated later on 2026-11-02:** Menu Builder added to "What Kits, Inventory and Menu
Builder can rely on", with the math contract it reuses; two choices that would make its job hard
(M1, M5) were flagged, and **both were approved by Stephen the same day and are folded in**: a
house recipe can have its own conversion, and the costing math lives in one shared file. Stephen
also confirmed what "portion" means and archived the duplicate Chicken and Dumpling (#52). Worktree `~/Developer/boxkitchen-costing`, branch `recipe-costing`.

Target files: a new page, `tempest_recipe_costing.html`, copied from `tempest_costing.html` as its
template; a new shared file, `assets/recipe-math.js` (M5), with its own check,
`scripts/check_recipe_math.py`; and `scripts/check_recipe_costing.py`. `CLAUDE.md` gets one line
corrected in Slice 2, when the shared file is created. At the very end, and only then: a
**Recipes** tab on `tempest_costing.html`, `BUILD_PLAN.md` (B4), and the rest of `CLAUDE.md`.

- **`index.html` is not touched** — the Recipe Costing tile already leads to the costing page.
- **`assets/kitchen.css` is not expected to change** (see Constraints).
- **The `Recipes` table and `recipe_dashboard.html` are not touched at all** (see "What Kits,
  Inventory and Menu Builder can rely on").

---

## What it is for

For every house recipe: **what one batch costs, and what one unit of it costs** — a quart of
aioli, a pint of pickled onions, one dumpling — worked out from the prices already in the
ingredient price list (`ingredient_costs`), and moving with them.

Two things wait on that number:

- **Inventory's prepared items.** The monthly count cannot value the aioli in the prep cooler
  until a quart of aioli has a cost (`docs/inventory-guide.md`, "Out of scope": *valued at recipe
  cost per yield unit from Recipe Costing (B4.3)*). Unvalued prep at month end makes the true
  food cost read high.
- **Plate cost** — what one order of a dish costs — is **the next plan**. A plate is portions of
  these recipes plus bought items, and it needs menu dishes and portion sizes, which exist nowhere
  on the site yet.

BUILD_PLAN B4 says costing "depends on recipes being complete". This plan does not wait for that:
a recipe is costed as far as it can be, and always says what is missing.

---

## Decisions — Stephen, 2026-10-28 → 2026-11-02

| question | decided |
|---|---|
| What should it tell you | **Batch cost and cost per unit of yield**, and per portion — a portion size set on each recipe, such as *2 fl oz of aioli* (confirmed 2026-11-02). Plate cost is the next plan. |
| How recipe amounts become money | **Recipes stay exactly as written.** Each conversion — "1 qt sliced shallots takes 0.8 lb of shallots" — is recorded **once per ingredient** and reused by every recipe. Changes within one kind of measure (cups → quarts, ounces → pounds) are automatic. A line with no conversion yet says *needs a conversion*, never a guess. |
| How yields get filled in | **"As we build the recipe and I see the correct yield and portions."** Recipes are set up one at a time, in the tool; the yield and portion are entered when Stephen sets that recipe up. No bulk fill-in. A yield can be marked *estimate*. |
| Where it lives, who sees money | **On the Recipe Costing page, behind the manager PIN**, as a second view beside the ingredient price list. The Recipe Database shows no money and is unchanged. |
| Can a house recipe have its own conversion (M1) | **Yes** — *1 qt Spicy Green Sauce weighs 2.1 lb* — so a portion, a dish, or another recipe can use it by a different measure than its yield. Raised for Menu Builder; decided 2026-11-02. |
| Where the costing math lives (M5) | **One shared file**, `assets/recipe-math.js`, loaded by every page that costs anything — this one, Inventory, Menu Builder — instead of a copy in each. Decided 2026-11-02. |

### Decided in planning, not asked — overrule any of these

- **A separate file that looks like a tab.** To Stephen, *Recipes* is a second tab on the Recipe
  Costing page. Underneath, it is its own file, so the price-entry page — six slices and more than
  ten review rounds of hardening — is touched only twice, both small (Slices 1 and 7). Manager mode
  carries across: the costing page stores it in `sessionStorage['boxkitchen_mgr']`, and the new
  page reads the same key, so moving between the tabs does not ask for the PIN again.
- **The app never picks an ingredient.** It may *read* `2 qt.` out of `2 qt. sliced shallots` and
  propose it, and it starts the picker's filter with `sliced shallots`; a person taps the
  ingredient. The costing page's first rule, carried over.
- **Conversions are "as bought".** The question is *"How much of what you buy does it take to make
  1 qt?"* — so peel, stems and trim are inside the number, and a quart of diced onion costs what
  the onions it took cost.
- **One conversion per ingredient per kind of measure** in v1: one for volume, one for weight, one
  per count word (clove, head, bunch). A quart of sliced shallots and a quart of whole shallots
  share one. Good enough to price a menu; recorded as a known limit.
- **Lines that cost nothing on purpose** — water, `Salt TT`, `pepper` — can be marked **not costed
  on purpose**. They do not stop a recipe being complete; the total says how many were skipped.
- **Recipes inside recipes are in v1.** Jang Aioli is 4 cups of aioli base and gochujang; it cannot
  be costed without them.
- **Archived recipes are left out of the list.** A recipe used inside another still costs if it is
  archived, labelled *archived*.
- **The rename guard comes first** (Slice 1), before any recipe links to a price.

---

## Ground truth — read-only, 2026-11-02

Read through PostgREST with the site's anon key. Nothing written. The same numbers were read on
2026-10-28; nothing had changed in between.

### The recipe library — `Recipes`, edited on `recipe_dashboard.html`

- **55 recipes, all `location = Tempest`: 37 active, 18 archived** (`status`).
- Columns: `id, name, category, station, yield_text, ingredients, method, location, status,
  created_at`. **Nothing in a recipe is structured.** `ingredients` is one text box, one line per
  ingredient, typed the way a cook writes: `2 qt. sliced shallots`, `1 bottle red wine`,
  `Salt TT`. Nothing points at the price list or the order guide.
- **Multi-part recipes** — 10 of 55; 5 active (Bread & Butter Squash, Dumpling, Fava Santorini,
  Mac & Cheese, Pickled Onion & Pepper) — keep their parts in the same box, separated by header
  lines such as `— CHEESE BASE —`. The Recipe Database's edit form shows the whole box as one
  block and saves it back as it was.
- **281 ingredient lines in the 37 active recipes:**

  | measured by | lines | e.g. |
  |---|---|---|
  | volume | 163 | `2 C Lentils`, `1½ Tbsp Salt`, `2 qt. sliced shallots` |
  | count | 75 | `10 ea Garlic clove`, `½ bunch Thyme`, `1 can chipotle chiles`, `3 inch ginger` |
  | weight | 16 | `5# Sweet onion`, `2.5 lb. Velveeta cheese`, `32 oz. soy` |
  | no amount | 27 | `Salt`, `Ribeye`, `pork or veg stock to cover`, `AP flour` |

- **One unit, many spellings:** `C` / `c.` / `cup` / `cups`; `Tbsp` / `TB.` / `Tb.`; `#` / `lb` /
  `lb.`; `ea` / `ea.` / `each`; `qt` / `qt.` / `quart`.
- **`oz` is ambiguous.** In Chili Lemongrass Dressing, `32 oz. soy` and `32 oz. water` are surely
  fluid ounces; Mac & Cheese's `8 oz. butter` is weight. The text cannot tell them apart.
- **Yields: 2 of 55** have anything in `yield_text`, and neither is a number: `4X batch` (Chili
  Lemongrass Dressing) and `2 skewers per order` (Duck Hearts, archived).
- **Recipes used inside recipes**, by name in the text: `aioli base` (Jang Aioli); `Aioli`
  (Horseradish Blue Cheese Dressing); `roasted garlic` (5: Horseradish Blue Cheese, Mac & Cheese,
  Ribeye, Roasted Garlic Aioli, Roasted Red Pepper Aioli); `mayo` (Mac Salad and both aiolis);
  `chicken stock` (both Chicken & Dumplings, Onion Soubise); Pork Belly's `cooking liquid
  (reserved from braise)`. **The library has no active aioli base or roasted garlic recipe** —
  Basil Aioli is archived, and Garlic Confit may be what "roasted garlic" means. Chicken Stock is
  on the price list, bought.
- **A likely duplicate:** *Chicken & Dumpling (Soup Base)* (#19) and *Chicken and Dumpling* (#52)
  are both active, with the same ingredients. Stephen chose #19 for Kits. **Stephen archived #52
  later on 2026-11-02** (confirmed read-only: #19 active, #52 archived), so active recipes are now
  **36**, with **268** ingredient lines. The counts above are as first read.
- The Recipe Database reads `select=*` with no location filter. In manager mode it adds, edits,
  archives, and hard-deletes (typed-name confirm).

### The price list — `ingredient_costs`, edited on `tempest_costing.html`

- **166 rows, all active, all priced**: 160 on order-guide items, 6 off-guide (Philly roll 8 in,
  Tobiko arare, Coriander ground, Cheddar jack shred, Tomatoes 5x5, Spitzenburg apples).
- A price is **pack quantity, pack unit, pack price**; unit cost = price ÷ quantity (`unitCost()`).
  Pack units in use: lb 82 (2 spelled `Lb`), oz 23, each 18 (1 `Each`), gal 10, bunch 10, 1/2 gal
  5, fl oz 4, qt 3, can 3, ml 2, bottle 1, L 1, g 1, bag 1, dozen 1, pt 1. **Mostly weight and
  count — while recipes are mostly volume.** That gap is what conversions are for.
- **A price shows the order guide's name, not its own.** `nameOf()` returns the order item's
  *current* name, and every edit re-saves the row's own `name` from the order guide. See
  "Order-ID reuse" below.

### Coverage — what the recipes use against what is priced

By name, by hand, so approximate:

- **Most recipe ingredients are already priced** — mirin, gochujang, Velveeta, mascarpone,
  guajillo, tahini, harissa, Old Bay, lemongrass, pork belly, ribeye, crème fraîche, buttermilk,
  shallots, peeled garlic, chicken stock, and so on.
- **13 are on the order guide but unpriced** — see the leftovers.
- **About a dozen are on neither the order guide nor the price list**: **olive oil** (in 10 active
  recipes), saltines, oyster sauce, Thai chili, serrano, tarragon, celery seed, fennel seed,
  turmeric, ground cinnamon, red wine, Jimmy Nardello peppers. Some are probably on the guide
  under another name (vegetable oil → *Soy bean oil salad*? cherry tomato → *Toy box tomato*?
  macaroni → *Elbow noodles*?); the rest need an off-guide price (✎ Custom) on Ingredient Costs.
  Answered line by line as each recipe is set up.

### The price-list leftovers

| leftover | today | blocks recipe costing? |
|---|---|---|
| **Unpriced food items** | **49** active food items have no price (about 37 on 2026-10-20; the guide has grown since — Jack Cheese, Dino Kale and Redbor Kale were added that day). Three are the placeholders below and one is staff coffee. **13 appear in active recipes:** bay leaves (10 recipes), Kewpie mayonnaise, kombu, sake, yellow split peas, baking powder, baking soda, brown sugar, champagne vinegar, distilled white vinegar, ground cumin, nori, honeynut squash. Greek yogurt and slab bacon also have unpriced rows, but each has a second, priced version (Straus Greek yogurt; Asia Intl slab bacon). | **Not the build.** They keep the recipes that use them from being *complete*: each such line says *no price yet*, with a link to price it. Price these 13 first. |
| **Bubu arare pack size** | Still **1,210.58 oz** at $185.88. It should be 126.96 oz, as the Tobiko arare row has. | **No.** No recipe uses arare. A one-minute fix on Ingredient Costs; it matters to the inventory count. |
| **Placeholder order items** | `empty place` ×2 (#268 Cooks Produce / Fruit, #269 Cooks Produce / Peppers) and `Hi guys xoxo` (#281 Asia Intl / Pork). Active, unpriced. | **No.** Not ingredients, and with no price they never reach the recipe picker. Rename or retire them on the Orders page. |
| **Order-ID reuse** | Nothing mismatched today: every price row's saved name matches its order item. | **Does not block the build; shapes the design.** On 2026-10-20 the Orders page was found renaming summer items in place into fall items (#270 Heirloom → Arrow Cabbage, #267 Plouts → Dried Cranberries). A price follows the order item's id and shows its *current* name, so a renamed item carries the old item's price under the new name, silently. A recipe linked to that price would start reading *Arrow cabbage* at the tomato price. Guarded twice: Slice 1 marks it on the price list; Slice 3 makes each recipe line remember the name it was linked under. |

---

## The spine

> **A recipe cost is a number someone will price a menu with and value a shelf with. Every slice
> makes a wrong cost harder to produce, easier to see, and never silent.**

Four rules, and everything below obeys them:

1. **Never a guess dressed as a fact.** A line that cannot be costed says why. A recipe total says
   what it leaves out. A cost per unit appears only when every line is accounted for. Anything
   built on an estimate — a yield, a conversion, a recipe inside — says *estimate*.
2. **The app never picks an ingredient for you.** It may propose the amount and unit it reads from
   the text; the ingredient is always a person's tap.
3. **The recipe the cooks read is never changed by costing.** This page reads `Recipes` and never
   writes to it.
4. **A link is to what was there when it was made.** If the recipe line's text, the ingredient's
   name, or the price's pack unit changes afterwards, the line says so and stops counting until a
   person looks.

---

## The design

### What the manager sees — the list

```
┌───────────────────────────────────────────────┐
│ ← Home     Tempest RECIPE COSTING    Manager ●│
│ [ Ingredients ][ Recipes ]                    │
│ [ Filter recipes…                           ] │
│ 36 recipes · 3 complete · 6 started           │
├───────────────────────────────────────────────┤
│ Jang Aioli                              Sauce │
│   $14.20 batch · makes 1 gal (estimate)       │
│   $3.55 / qt · $0.22 / 2 fl oz portion        │
│ Kabayaki                                Sauce │
│   $22.10 so far · 3 of 8 lines not costed     │
│ Bread & Butter Squash                 Pickles │
│   not started · 15 lines                      │
└───────────────────────────────────────────────┘
   (figures are illustrations, not data)
```

### One recipe

```
┌───────────────────────────────────────────────┐
│ ← Recipes   Kabayaki            Sauce · Saute │
│ Makes   [ 3   ] [ qt    ▾]  ☐ estimate        │
│ Portion [ 2   ] [ fl oz ▾]                    │
├───────────────────────────────────────────────┤
│ 4 cups mirin                                  │
│   Mirin · Birite     4 cup → 0.25 gal   $4.10 │
│ 4 cups sake                                   │
│   Sake · Birite        no price yet   Price → │
│ 2 ea onion                                    │
│   Yellow onions          needs a conversion   │
│   How much of what you buy is 1 each?         │
│ 2 pieces kombu                                │
│   not linked                         [ Link ] │
├───────────────────────────────────────────────┤
│ $22.10 so far · 3 of 8 lines not costed       │
│ 1 no price · 1 needs a conversion · 1 not linked │
└───────────────────────────────────────────────┘
   (figures are illustrations, not data)
```

- The recipe's own words are always the first line, exactly as the Recipe Database shows them.
  What costing made of them sits underneath.
- A multi-part recipe shows its part headers (`— CHEESE BASE —`) where the text has them.
- *Not costed* is the yellow highlighter (`.ing-pack.unset`'s fill in `kitchen.css`), not red.
  Complete is not green.
- **Price →** opens Ingredient Costs (the whole list; the price list reads nothing from its
  address, and an unpriced item isn't in its list anyway: it's priced through ＋ Add). Coming back
  (the Recipes tab, a refresh, or Safari's back) picks up the new price.

### How a line is costed

1. **Amount and unit**, confirmed by a person (proposed from the text).
2. **What it is**: one price-list row, **or** another recipe, **or** *not costed on purpose*.
3. **Same kind of measure** as the price's pack unit → converted automatically:
   *cost = amount in pack units × pack price ÷ pack quantity.*
4. **A different kind** (the recipe says quarts, the price is per lb) → the ingredient's
   conversion is used: *1 qt = 1.1 lb as bought*. None yet → *needs a conversion*.
5. **Another recipe** → the amount in that recipe's yield unit — through that recipe's own
   conversion when it is measured another way (*2 oz* of a sauce made by the quart) — × its cost
   per yield unit. That recipe must be complete and have a yield; otherwise the line says which it
   lacks.

A line is **not costed** — never $0 — and says why, when:

| reason | the line says |
|---|---|
| not linked yet | *not linked* |
| the linked item has no price | *no price yet* · Price → |
| units of different kinds, no conversion | *needs a conversion* |
| the price's pack unit, or a recipe's yield unit, changed kind since the conversion was made (re-entered from lb to case) | *conversion no longer matches — was lb, now case* |
| the ingredient's name changed since the link was made | *renamed — linked as Heirloom tomato, now Arrow cabbage — check* |
| the linked price row was retired | *price retired — relink* |
| a recipe inside is not complete | *uses Roasted Garlic Aioli, which is not complete* · Open Roasted Garlic Aioli |
| a recipe inside is complete but has no yield | *uses Roasted Garlic Aioli, which has no Makes yet* · Open Roasted Garlic Aioli |
| a recipe used by another measure than its yield, with no conversion for it | *needs a conversion — Aioli base is made by the qt* |

### Units

Built into the page. Standard conversions never change, so they are not a table.

| kind | units — any spelling; case, plurals and a trailing dot ignored |
|---|---|
| weight | g, kg, oz, lb (`#` = lb) |
| volume | tsp, tbsp, fl oz, cup, pt, qt, 1/2 gal, gal, ml, L |
| count | each (`ea`); dozen = 12 each. **Every other count word is its own unit** — bunch, clove, head, sprig, can, bottle, jug, tube, sheet, piece, bag, case, box, inch — and converts only to itself. |

- **`oz` always means weight.** A liquid measured in ounces is set to `fl oz` when the line is
  linked: the page proposes `oz` for `32 oz. soy`, and the person changes it. This is the one trap
  in the list, so a hint appears beside the unit box whenever an `oz` line meets a price sold by
  volume.
- Amounts read: `2`, `1.5`, `½`, `1½`, `1 1/2`, `1/2`. `5#` reads as 5 lb.

### Conversions

Asked from the line that needs one: *"How much of what you buy does it take to make 1 qt?"* —
answered in the price's pack unit, with an *estimate* box and an optional note (`sliced`,
`juiced`). Stored once per ingredient per kind of measure; every recipe that uses the ingredient
that way uses it. Changing one asks first when the new number is ≥10× or ≤1/10 of the old (the
costing page's magnitude check, carried over), and says how many recipes it moves.

Where the numbers come from is Stephen's call: weigh it once in the kitchen, or ask for a standard
starting figure and mark it *estimate*.

**A house recipe can have conversions too** (M1, approved 2026-11-02): *How much does 1 qt of
Spicy Green Sauce weigh?* · *How much does 1 each pork belly, cooked, weigh?* Asked from a line or a
portion that needs one, or set beside **Makes** on the recipe. It ties another measure to the
recipe's yield unit, measured **as made** rather than as bought, under the same rules: one per kind
of measure, the *estimate* box, the magnitude check, and a guard if the yield is later re-entered
in a different kind of unit.

### Yield and portion

Per recipe: **Makes** (amount, unit, *estimate* box) and **Portion** (amount, unit; optional).
From those:

- **cost per yield unit** = batch cost ÷ yield — shown only when the recipe is complete;
- **cost per portion** = cost per yield unit × the portion in yield units. A portion measured
  another way than the yield — a sauce made by the quart, portioned by the ounce — goes through the
  recipe's own conversion; with none yet, the cost per portion says *needs a conversion*.

Both say *estimate* if the yield, any conversion, or any recipe inside is an estimate.

---

## Tables — SQL Stephen runs; nothing is created from a session

Four new tables, `location`-scoped like everything else. **`Recipes` and `ingredient_costs` are
not altered.**

| table | one row per | key columns |
|---|---|---|
| `recipe_lines` | ingredient line of a recipe, once linked | `recipe_id, line_text, occurrence, component, qty, unit`, then `ingredient_cost_id` **or** `sub_recipe_id` **or** `skip`; `linked_name, active, updated_at`. Unique `(recipe_id, line_text, occurrence)` |
| `ingredient_conversions` | price-list row, per kind of measure | `ingredient_cost_id, from_kind, from_qty, from_unit, to_qty, to_unit, estimate, note, updated_at`. Unique `(ingredient_cost_id, from_kind)` |
| `recipe_conversions` | recipe, per kind of measure (M1) | `recipe_id, from_kind, from_qty, from_unit, to_qty, to_unit, estimate, note, updated_at` — `to_unit` in the yield unit's kind. Unique `(recipe_id, from_kind)` |
| `recipe_yields` | recipe | `recipe_id, yield_qty, yield_unit, yield_estimate, portion_qty, portion_unit, updated_at`. Unique `(recipe_id)` |

Choices worth saying out loud:

- **A line is keyed by its text.** `line_text` is the line exactly as the recipe had it (trimmed)
  when it was linked; `occurrence` is 2 for the second identical line in one recipe (Pork Belly
  lists `salt` twice). Every time a recipe opens, its current lines are matched to the stored ones
  by text. A current line with no match is *not linked*; a stored line with no match is listed
  under **No longer in the recipe** and counts for nothing. So an edit in the Recipe Database —
  even a typo fix — can unlink a line, but it can never leave an old amount silently costed. To
  keep re-linking quick, an unmatched old link is offered on the new line as one tap (*Use the old
  link: Mirin · Birite, 4 cup*), never applied by itself.
- **A line links to a price row, not an order-guide item**, and remembers `linked_name` — the name
  it was linked under. That catches renames in place (the order-ID reuse), relinks made on the
  price list, and off-guide items alike.
- **Saving is an upsert** on the unique key (PostgREST `on_conflict` with `Prefer:
  resolution=merge-duplicates`), as Inventory does, so a retry after a lost response cannot make a
  second row. The key is a **full** unique index, not a partial one, because PostgREST's
  `on_conflict` cannot target a partial index. A dismissed line is `active = false`; if its text
  comes back, the upsert reactivates it, and the name guard still applies.
- **Recipe conversions are a table of their own**, not a `recipe_id` column added to
  `ingredient_conversions`. One table would need a unique key over a column that is empty on half
  its rows; Postgres lets duplicates through such a key unless it is declared `nulls not distinct`
  (Postgres 15 and later), and PostgREST's upsert cannot aim at the usual workaround, a partial
  index. Two tables of the same shape keep plain keys, and the math sees no difference — a
  conversion reaches `lineCost()` as values either way.
- **No table has a delete policy** — the site's pattern.
- **Deleting a recipe in the Recipe Database.** `recipe_lines.recipe_id`,
  `recipe_yields.recipe_id` and `recipe_conversions.recipe_id` are `on delete cascade`: a deleted
  recipe takes its costing with it.
  `recipe_lines.sub_recipe_id` is `on delete restrict`: **a recipe used inside another cannot be
  hard-deleted** until that line is unlinked, and the Recipe Database will then say "Delete failed
  — try again" — a poor message for a correct refusal. Archive, the everyday path, is unaffected.
  See Risks, and the note for Kits.
- **The line's check constraint:** either `skip` with no target, or an amount, a unit and exactly
  one of `ingredient_cost_id` / `sub_recipe_id`; and `sub_recipe_id <> recipe_id`. Longer loops
  (A uses B uses A) are refused by the page when linking, and the math stops at depth 6 regardless.

---

## Where the math lives

**In one shared file, `assets/recipe-math.js`** (M5, approved by Stephen 2026-11-02), loaded by
every page that costs anything: this one, Inventory when it values prepared items, and Menu
Builder. Three small layers — units, `lineCost()`, `recipeCost()` — keeping the contract written
under Menu Builder, in the next section.

- **Pure functions only.** No page, no `api()`, no table, no screen. Every function is handed its
  data — prices, lines, yields, conversions — and returns numbers and reasons; each page does its
  own reading and its own display. That is what lets three different pages share it.
- **One name on the page.** Everything hangs off a single object, `RecipeMath`, so nothing in the
  file can collide with a page's own functions.
- **Loaded with a version**, `assets/recipe-math.js?v=N`, like `kitchen.css`. A change to the file
  bumps `?v=` on every page that loads it, and all of them must agree — otherwise a phone holding
  an old copy works out yesterday's arithmetic.
- **Its own check**, `scripts/check_recipe_math.py`, run the way the site's other checks run
  (headless Chrome): the fixtures to the cent, the deliberate breaks, and every page that loads the
  file loading the same `?v=`. It runs before any PR that touches the file, from whichever window.
- **The site's first in-house shared script.** `CLAUDE.md` says "there is no shared JS" (the
  vendored SortableJS and SheetJS in `assets/vendor/` are shared, but are not ours). That line is
  corrected in the same PR that creates the file — Slice 2 — and not left to the end, because
  every window reads `CLAUDE.md`.

Two other ways were weighed and set aside:

- **A database view** computing the costs. One source of truth — but every fix to the math becomes
  SQL Stephen pastes into the editor; recipes inside recipes and unit conversion are harder to test
  in SQL than in this repo's stubbed-browser harness; and nothing else on the site works that way.
- **A copy in each page**, kept honest by a check that runs every copy over the same fixtures — how
  the site already handles `api()`. This was the first choice, while only Inventory was going to
  share the math. With Menu Builder it would be three hand-kept copies of the unit table and the
  arithmetic, which is how one page ends up a cent off the others.

---

## What Kits, Inventory and Menu Builder can rely on

The Kits window reads this section: Kits (B5, *mise en place per recipe*) builds on the same
recipe library.

**Checked against `~/Developer/boxkitchen-kits/docs/kits.md`** (draft, unapproved, 2026-11-02),
whose "Overlap with Recipe Costing" was written before this plan existed. Its three needs all
hold: `Recipes.ingredients` stays one text field with its `— PART —` headings; recipe ids 5, 54,
43, 14, 19, 25, 24 and 46 stay the same rows; no ingredient name is rewritten. **Its question —
"how will a recipe's ingredient list be stored?" — is answered by its first option: a new table
beside the text, the text untouched. No change for Kits.** On its clean-up list: Kits uses
Chicken & Dumpling **#19**, by Stephen's choice, so Costing costs #19 too. The amounts it expected
Costing could not price — Honey Harissa Buffalo's `1 ea. butter`, `1 jug. honey`, `1 tube harissa
paste`; Pork Belly's `thyme` — need no edit to the recipe here: a count word is costed through a
conversion (*1 jug honey = 5 lb as bought*), and a line with no amount is linked with one, or marked
*not costed on purpose*. Editing the recipe text is still fine; it unlinks the edited lines here,
and Kits' keywords keep working as long as the names stay recognisable.

- **The `Recipes` table is not altered by this plan, and this page never writes to it.** A
  recipe's `id` is the shared key.
- **`recipe_lines`** holds each linked ingredient line as data: amount, unit, which price-list item
  it is (and through it the order-guide item and vendor) or which recipe it is, the part it belongs
  to (`component`), and the exact text it came from. **Only lines Stephen has linked exist** — a
  recipe not yet set up has none — so a reader must not assume a recipe's lines are complete, and
  must match `line_text` against the current recipe text the way this page does, or it will read
  stale lines.
- **`recipe_yields`** holds each set-up recipe's yield and portion, and **`recipe_conversions`**
  ties other measures to its yield (*1 qt = 2.1 lb*).
- **One door.** Only the recipe costing page writes these four tables, unless this plan changes.
- **If Kits wants structured ingredients to become the master** — replacing the text box, or
  editing amounts — that changes this plan's matching rule (`line_text`). Come back here first;
  the two plans change together.
- **If Kits changes `recipe_dashboard.html`:** a recipe used inside another can no longer be
  hard-deleted (see Tables). Kits may want a clearer message there than "Delete failed".
- **Inventory, prepared items:** value per container = cost per yield unit × the container in yield
  units. That needs a complete recipe with a yield, and a container unit that converts to it —
  directly (qt, pt, gal, lb, oz, each), or through the recipe's own conversion. A *1/6 pan* is not
  a unit here; Inventory would define it as a volume.
  Values freeze at close like every other line. The math is `assets/recipe-math.js` — Inventory
  loads it rather than copying it (M5).

### Menu Builder — `~/Developer/boxkitchen-menu`

A PIN-only sandbox for **draft dishes**, kept apart from the Recipe Database and Recipe Costing
until a dish is real (Stephen, 2026-11-02; its plan, `docs/menu-builder.md`, is not written yet).
A draft line is a raw ingredient at its live price (read only), a house recipe (a typed estimate
until that recipe is costed here), or an ingredient not bought yet, with a typed name and a
guessed price marked as a guess. It shows menu price → food cost %, and target % → suggested
price. It reuses this plan's **quantity-to-cost math**, and its draft lines are meant to match this
plan's line shape so a dish can later be promoted into a real recipe — by hand at first, by a
button later.

**What it can rely on — the math contract.** The math lives in `assets/recipe-math.js` (M5), which
Menu Builder loads; each part keeps this contract from the slice that adds it (2, 3, 5 and 6):

1. **Units** — normalise a spelling, name its kind, convert within a kind — exactly the table in
   "Units", and nothing else.
2. **`lineCost()`** looks nothing up and touches no table. In: an amount and unit; a price as
   *values* (`pack_qty, pack_unit, pack_price`), wherever it came from; a conversion as values,
   if one is needed. Out: the cost, **unrounded** — or no cost and the reason, from the reasons
   table under "How a line is costed" — and which inputs were soft. A guessed price is simply a
   price passed in marked as a guess.
3. **`recipeCost()`** is built on 2: the text matching, recipes inside recipes, the yield. Its
   exact signature and result are under "Slice 5a as built"; callers pass each price row as values
   with its display `name` (the order-guide name when linked), which the rename guard compares.
   Slice 5b adds the input `recipeConversions` and two results: **`asPrice`** (the recipe as a
   price — `{pack_qty: yield qty, pack_unit: yield unit, pack_price: total}`, or `null` with no
   yield — for costing any amount of a recipe with `lineCost()`) and **`ownConversions`** (each of
   the recipe's rows with `matches`: the yield-changed guard, decided once). See "Slice 5b as
   built". **Slice 6** adds three optional inputs — **`recipes`** (every recipe the caller can
   read, archived included, by id), **`yields`** (`recipe_yields` rows for any recipe), **`depth`**
   (levels above the recipe asked about; default 0, a dish passes 1) — the line kinds `'recipe
   missing'`, `'recipe loop'`, `'too deep'`, `'recipe not complete'`, `'recipe has no yield'` (plus
   `'renamed'` for a renamed recipe), and the line field **`inner`**. Without `recipes`, a recipe
   line stays `'recipe inside'` exactly as in 5a. See "Slice 6 as built". Out: the
   cost so far, whether it is complete, every reason, the soft inputs, and the cost per yield unit
   when there is a yield. **It never returns nothing for an incomplete recipe.** Hiding a per-unit
   cost until a recipe is complete is this page's display rule, not the math's — so Menu Builder
   can see how far a recipe has got and fall back to its typed estimate.
4. **Rounding happens only on screen.** A dish summed from rounded lines would disagree with this
   page by cents.
5. **The loop stop at depth 6 counts from whoever calls**, a dish included. Exactly: the recipe
   asked about is at `depth` (0 from Recipe Costing, 1 from a dish); a recipe inside sits one
   deeper, and is costed only while that is 6 or less. The line that would reach depth 7 reads
   `'too deep'`. So from Recipe Costing, recipes down to depth 6 are costed; from a dish, one
   level fewer.

And around it:

- **Draft dishes do not go into `Recipes` or `recipe_lines`.** Both are read as the real thing —
  by the cooks in the Recipe Database, by this page's list, by Kits. Menu Builder keeps its own
  tables.
- **Prices and conversions stay read only there.** A real ingredient that *needs a conversion*
  gets a link to Recipe Costing to add one — a link, not a second door, the way Inventory sends a
  missing price to Ingredient Costs. A guessed ingredient is not on the price list, so its guess is
  typed in the unit the dish uses, or Menu Builder keeps a conversion of its own beside the guess.
- **The line shape, for promotion later.** A draft line holds `qty`, `unit`, exactly one of
  `ingredient_cost_id` / `sub_recipe_id` / a guess, and `linked_name` — as `recipe_lines` does.
  Three things promotion will meet: it has to write the recipe's text first and key each line to it
  by `line_text` and `occurrence`; a guessed line cannot be promoted until the ingredient has a real
  price on Ingredient Costs; and a promote button would be a second writer of `recipe_lines`, which
  is a change to this plan when it comes.

**Choices in this plan that made Menu Builder's job hard.** M1 and M5 were approved by
Stephen on 2026-11-02 and are folded in; M2–M4 are fixed by the contract above.

| # | the choice | why it is hard for Menu Builder | recommended | status |
|---|---|---|---|---|
| **M1** | **Only price-list rows can have a conversion.** A recipe used inside another, and a portion, must be measured the same kind of way as the recipe's yield. | A dish is mostly portions of house recipes, by weight or by count — *4 oz pork belly*, *2 dumplings*, *2 oz Spicy Green Sauce* — and a yield is often in another measure. If Pork Belly's yield is entered as *2 each*, then *4 oz* of it cannot be costed at all. | Let a **recipe** have conversions, as a price row does (*1 qt Spicy Green Sauce = 2.1 lb*). That also lifts the same-kind rule for portions and for recipes inside recipes here, and gives Inventory's containers a way in. Built as a fourth table, `recipe_conversions` — see Tables for why not a column. | **Approved 2026-11-02, folded in** — Decisions, How a line is costed, Conversions, Yield and portion, Tables, Slices 0, 5 and 6. |
| **M2** | **The math was one recipe-shaped function**, `recipeCost(recipeId)`, reading the recipe text and `recipe_lines`. | A draft dish is neither; Menu Builder would have had to copy the text matching to reach the arithmetic. | Three layers. | Fixed — contract 1–3. |
| **M3** | **Prices and conversions would have been looked up by id inside the math.** | A guessed price has no row, and must not get one. | `lineCost()` takes values, not ids. | Fixed — contract 2. |
| **M4** | **"Estimate" was a single yes/no.** | Menu Builder adds a third kind of soft number — the guess — and Stephen wants it named. | The math says *which* inputs were soft (an estimated yield, an estimated conversion, a guessed price) and for which ingredient; each page picks its own words. | Fixed — contract 2–3. |
| **M5** | **The math is copied into every page that needs it** ("Where the math lives"). | Menu Builder is the third page, after this one and Inventory. Three hand-kept copies of the unit table and the arithmetic are how one page ends up a cent off the others. | One shared file, `assets/recipe-math.js`: pure functions only — no page, no `api()`, no table — loaded with a `?v=` like `kitchen.css`, with a check of its own. It would be the site's first shared script written in-house: `CLAUDE.md` says "there is no shared JS" (the vendored SortableJS and SheetJS in `assets/vendor/` are shared, but are not ours). The `CLAUDE.md` line is corrected in Slice 2. | **Approved 2026-11-02, folded in** — Decisions, Where the math lives, Slices 2–3, Constraints, Risks. |

**Found while planning**, for whoever next touches `recipe_dashboard.html`: `formatIngredients()`
and `formatMethod()` colour the part headers with an inline `#e85d3a` inside a JS string — a colour
from outside the token set, which `check_styling.py` does not see because it is built at runtime.

**D11 (open Recipe Costing at one ingredient)** is not built. The entry points exist —
`openConv(ingredient_cost_id, unit)` and `openRecipeConv(recipeId, unit)` — so an address hook is a
few lines; it is settled when Menu Builder Slice 5 is planned, as a change to this plan.

---

## Slices

Eight, small, safe before fast. Each is reviewable in one sitting and leaves things safer than it
found them. The new page stays **unlinked** — reachable only by its address — until Slice 7. From
Slice 2 on, every piece of arithmetic goes into `assets/recipe-math.js`, never into the page.

**Shipping (planner's decision, 2026-11-05):** Each slice ships to main as its own PR once Stephen
approves it, from a branch made from origin/main (Menu Builder's Slice 2 waits for this plan's
Slice 3 on main). Slice 7 is the last PR, not the only one.

### Slice 0 — Ground truth and tables *(no app code)* · **blocks everything**

- **Read-only, Stephen runs:** one query over `pg_policies`, `information_schema.columns` and
  `pg_constraint` for `Recipes` and `ingredient_costs` — to confirm `Recipes.id`'s type, whether
  `Recipes` has a delete policy, and the RLS pattern to mirror.

  > **DONE 2026-11-02.** Stephen ran one read-only query over `pg_policies`, `pg_class`,
  > `information_schema.columns`, `pg_constraint` and `pg_indexes` for `Recipes` and
  > `ingredient_costs`, plus `version()`. It showed:
  >
  > - **PostgreSQL 17.6.**
  > - **`Recipes.id` is `bigint` identity**, primary key `Recipes_pkey`. No other constraints,
  >   no foreign keys. `location` is nullable with **no default** (all 55 rows read `Tempest`);
  >   `status text not null default 'active'`.
  > - **`Recipes` has a DELETE policy** (`Recipes delete`, `using (true)`), so hard delete from
  >   the Recipe Database is live. The cascade and restrict rules under Tables are therefore
  >   real paths, not theory. Its policies are for role `public`, with RLS on.
  > - **`ingredient_costs.id` is `bigint` identity.** `location text not null default
  >   'Tempest'`; `order_item_id` is a nullable FK to `order_items(id)`; the partial unique
  >   index `ingredient_costs_one_active_per_order_item`. Policies `ic_sel` / `ic_ins` / `ic_upd`
  >   are for **`anon` only** (with `using (true)` / `with check (true)`); no delete policy; RLS on.
  > - **The pattern to mirror:** RLS on; separate SELECT / INSERT / UPDATE policies,
  >   `using (true)` / `with check (true)`; no DELETE policy; `bigint` identity ids;
  >   `location text not null default 'Tempest'`. Roles **`anon, authenticated`**, as the plan
  >   says and as Inventory's newer tables do (a superset of `ingredient_costs`' `anon`).
- **The SQL:** the four tables, keys, checks, foreign keys and RLS (select / insert / update for
  `anon, authenticated`; no delete) in one transaction, ending with a select confirming each table
  exists with 0 rows. Dollar-quoted text. Proved first against a throwaway local Postgres shaped
  like Supabase, as Inventory's was: a duplicate line refused; an upsert retry updating one row; a
  line with two targets refused; a second conversion of one kind for one price row, or for one
  recipe, refused; delete refused; a recipe delete cascading to its lines, yield and conversions; a
  sub-recipe delete refused.

  > **WRITTEN 2026-11-02, not yet run.** `docs/recipe-costing-slice0.sql` (copy at
  > `~/Downloads/recipe_costing_setup.sql`). One transaction; a `do` block raises — undoing
  > everything — unless all four tables have 0 rows, there are exactly 12 policies, and none is a
  > delete policy. Choices the plan left open: `from_kind` is `volume`, `weight`, or the count
  > word itself (`clove`); a yield's and a portion's amount and unit are both set or both empty;
  > two extra indexes on `recipe_lines` (`ingredient_cost_id`, `sub_recipe_id`) for the
  > "where is this used" lookups. `ingredient_cost_id` has no on-delete rule (price rows are
  > never deleted; Postgres refuses it if one ever is).
  >
  > **Proved against a throwaway local Postgres 17** shaped like Supabase (`anon` and
  > `authenticated` roles; `Recipes` and `ingredient_costs` with their columns, policies and the
  > real 55 and 166 ids), the file sent as one message the way the SQL editor does — **41 of 41**:
  > as `anon`, a line saved by upsert and a retry updating that one row; a duplicate line
  > refused; a second identical line kept as occurrence 2; two targets, no target, skip with a
  > target, no amount, a zero amount, a recipe inside itself, an unknown recipe and an unknown
  > price row each refused; a sub-recipe line saved; a line dismissed by update; a second
  > same-kind conversion refused for a price row and for a recipe, another kind allowed, a
  > conversion upsert keeping one row; a second yield row and a yield without a unit refused;
  > delete refused on all four tables, both without a grant and with Supabase's default delete
  > grant (no policy → deletes nothing); `authenticated` can read; deleting a recipe used inside
  > another refused; deleting a recipe cascading to its line, yield and conversion; exactly
  > select / insert / update policies on each table. A copy with a check that cannot pass
  > raised and left **no tables and no policies**; the real file then applied cleanly.
  > Not proved: Supabase's own grants and PostgREST's schema reload, which only the real run
  > shows — hence the read-only GETs after it.
  >
  > **To undo it**, if ever needed (Stephen runs it; it deletes the four tables and their data):
  > `drop table public.recipe_lines, public.ingredient_conversions, public.recipe_conversions,
  > public.recipe_yields;`
- **Tidy-ups for Stephen, not blocking:** Bubu arare's pack (126.96 oz); ~~archiving Chicken and
  Dumpling #52~~ (done 2026-11-02; #19 stays, the one Kits uses); the three placeholder order items.

**Done when:** the tables exist (confirmed read-only, 0 rows each), RLS matches the existing
pattern, and the delete behaviour is proved.

> **CLOSED 2026-11-02.** Stephen ran `docs/recipe-costing-slice0.sql` in the SQL Editor
> (Database, production). Verified independently, read-only, through PostgREST with the site's
> anon key: all four tables answer 200 with `content-range */0` — `recipe_lines`,
> `ingredient_conversions`, `recipe_conversions`, `recipe_yields`, 0 rows each. Embedded reads
> (`recipe_lines` → `ingredient_costs` and → `Recipes` via `recipe_lines_sub_recipe_id_fkey`;
> `ingredient_conversions` → `ingredient_costs`; `recipe_yields` → `Recipes`) return 200, so
> PostgREST picked up the foreign keys. No row has been written by a session. Slice 1 is next,
> in a new build window.

### Slice 1 — The price list notices a rename *(`tempest_costing.html`)*

- A price row whose saved `name` is no longer its order item's name is marked on the Ingredient
  Costs list: *renamed on the order guide — priced as Heirloom tomato*. The yellow highlighter,
  not red.
- Editing a marked row asks once — *This price was saved for Heirloom tomato. Is it right for Arrow
  cabbage?* — because any save re-writes the name and clears the mark.
- Nothing changes by itself.

**Done when:** a renamed item is marked; editing it asks; an unrenamed item is untouched; proved
against a stubbed `api()` in `check_costing.py`, with all of its existing assertions still passing.

> **BUILT 2026-11-02, local commit, not pushed.** `tempest_costing.html`: `renamedFrom(it)`
> returns the row's saved `name` when it differs from its order item's current name — ignoring
> case and spacing, which do not make a different item; an off-guide row, or one whose order item
> the page cannot resolve, is never called renamed. `render()` adds *renamed on the order guide —
> priced as …* under the pack line, in a new page-only class `.ing-renamed` (the yellow
> highlighter, as `.ing-pack.unset`; the words carry the meaning on paper). `saveItem()` asks
> *This price was saved for X. Is it right for Y?* once, before the magnitude check, only when
> the row stays on the same order item; No writes nothing and leaves the mark. Nothing writes on
> load.
>
> **Proved** in `scripts/check_costing.py`, new scenario `renamed` (order item 169 renamed in
> place; a row differing only by case and spacing): 26 of 26 — marked, named, current name
> shown, yellow, on screen; case-only, unrenamed-linked and off-guide rows untouched; opening
> asks nothing; saving asks once with both names; No writes nothing; Yes writes once with the
> guide name and the mark clears; unmarked rows save without asking; no write on load. Four
> deliberate breaks each caught (never marks: 13 fails; case-sensitive: 3; save doesn't ask: 8;
> red fill: 1). `check_styling.py` clean. **Not clean:** the existing `provenance` scenario
> fails 5 `m29` invoice-bar height checks — identically on the page before this change, so
> pre-existing (likely layout under this Chrome), not caused by Slice 1; left for its own look.
> **Reviewed 2026-11-05** against `docs/review-checklist.md` and Constraints: no defects. Save is
> the only path that rewrites `name` (Retire/Restore PATCH only `active`); a re-link to another
> item is not asked about, by design; the mark is ink on the yellow highlighter, wraps at phone
> width, prints as words; no class renamed, no input added; nothing writes on load. Noted, not
> changed (plan is silent): the list's search does not match the old, priced-as name. Live
> read-only check the same day: 160 linked price rows, all 160 carry their order item's current
> name, none on a retired item — no live row is marked.
>
> **SHIPPED 2026-11-05** — PR #171, squash-merged as `ffe0e1d`; GitHub Pages deployed. Phone
> check by Stephen on his iPhone: the list looks normal, an item opens and cancels as before; no
> live row is renamed, so the mark was shown from the stubbed harness instead. Follow-up: the
> 5 `provenance` m29 failures were a test fault — the harness closed the modal with focus still
> in `#invDate`, so m83's `!inBar()` rightly refused to fold; the test now leaves the bar as a
> tap does and checks that first (page unchanged; m83's own test still fails if `!inBar()` is
> removed); full suite clean 679/679 three times.

### Slice 2 — The recipes, read-only *(new page)*

- `tempest_recipe_costing.html`, copied from `tempest_costing.html` (PIN gate, `api()` with its
  timeout), unlinked.
- **`assets/recipe-math.js` begins here** (M5): the units and the amount reader, with
  `scripts/check_recipe_math.py`. `CLAUDE.md`'s "there is no shared JS" is corrected in the same PR.
- The list of active recipes. Open one to see each line as written, the amount and unit the page
  reads from it, the part headers, and *not linked* on every line.
- Writes nothing.

**Done when:** every active recipe (36 on 2026-11-02) renders from live data read-only; every line
(268) appears, in order, under its part; the proposed amount and unit are right on hand-checked lines (including
`5#`, `1½`, `1 1/2`, `Salt TT`, `32 oz. soy`, `2 bay leaves`) — read by the shared file and proved in
`check_recipe_math.py`; the `CLAUDE.md` line is corrected; nothing is written.

**As built (2026-11-08, build window).**

- **Live counts moved before the build:** *Chilorio Sauce* (#58, 12 lines) was added on
  2026-11-06, so the slice was built and proved against **37 active recipes, 280 lines, 11 part
  headers** (Stephen's OK). By kind, as read: volume 160, count 77, weight 17, no amount 26; none
  unreadable; two read as `each` with no unit word (`2 bay leaves`, `20 large guajillo chiles`).
- **Two rulings by Stephen, 2026-11-08,** on text the plan did not settle (both in Chilorio):
  `1 Tbsp + 1 tsp dried Mexican oregano` — two amounts added — reads as **no amount** (why
  `two amounts`), entered by a person in Slice 3; never summed, never half-read. Any Unicode
  fraction (`⅓`, `¼`, `¾`, `⅛` …) reads as `½` does.
- **`assets/recipe-math.js?v=1`** — one object, `RecipeMath`, pure, unrounded:
  - `normaliseUnit(spelling)` → the unit's canonical name (`g kg oz lb tsp tbsp 'fl oz' cup pt
    qt '1/2 gal' gal ml L each dozen` and the own-unit count words), or `null`. Case, a trailing
    dot and a plural `s`/`es` are ignored; `#` = lb, `bu` = bunch, `C`/`c` = cup, `TB`/`Tb` = tbsp,
    `pint` = pt, `quart` = qt. Accepts every live `pack_unit`, `1/2 gal` and `Lb` included.
  - `unitKind(spelling)` → `'weight' | 'volume' | 'count'` or `null`.
  - `convert(amount, from, to)` → within a kind, exact US factors (1 fl oz = 29.5735295625 ml,
    1 lb = 453.59237 g); `null` across kinds, and between two different own-unit count words.
  - `units()` → `[{unit, kind}]` in table order, for a unit box.
  - `isPartHeader(line)` → `/^—.+—$/`, as `recipe_dashboard.html`'s `formatIngredients()`.
  - `readAmount(line)` → `{amount, unit, kind, words, unitWord}`; `unitWord:false` when `each`
    was assumed. No amount → `{amount:null, unit:null, kind:null, words, why}`, `why` one of
    `'no number' | 'two amounts' | 'unreadable'`. `words` is the rest of the line (Slice 3's
    picker filter). The reader never proposes `1/2 gal` from a recipe line.
- **`scripts/check_recipe_math.py`** — 167 assertions in headless Chrome (every spelling, every
  unit, 54 lines including every hand-checked one, 27 conversions) and 6 deliberate breaks, each
  caught: oz as volume; `#` not lb (twice: the spelling and the `5#` reader); `1 1/2` read as 1,
  as 2, as ½. Every page's `src="assets/recipe-math.js?v=N"` must agree. `--scan FILE` prints
  the live report.
- **`tempest_recipe_costing.html`** — unlinked; frame from `tempest_costing.html` (gate,
  `sessionStorage['boxkitchen_mgr']`, `api()` with its timeout, toast). One GET:
  `Recipes?select=id,name,category,station,status,ingredients&location=eq.Tempest&order=name.asc`;
  archived filtered out in the page. The list → tap a recipe → each line as written, `reads: 2 tbsp`
  (display rounds to 3 places; the value stays unrounded), part headers as `.vhead`, *not linked*
  as `.ing-pack.unset`. New classes `rc-back rc-title rc-sub rc-line rc-text rc-read`, page-only.
- **`scripts/check_recipe_costing.py`** — 67 assertions, scenarios `ok`, `fail`, `gate`: no
  request but a GET, ever; archived left out; Mac & Cheese's 9 rows and Chilorio's 4 in order
  under their parts with their reads; markup in recipe text shown as text; tap targets ≥44px;
  failed load → Try again → reads again; nothing read before the PIN. `--live` (local only,
  refuses under `CI`) rendered **37 recipes, 280 lines, 11 headers**, no writes.
- **`.github/workflows/recipe-costing-guard.yml`** runs both checks. `CLAUDE.md`: only the
  "no shared JS" line changed. `check_costing.py` and `check_styling.py` clean; `FS_REGISTER`
  unchanged (75).
- **Not proved here:** the phone check (after merge); the webfonts (the harness strips them).
- **Shipped as #181 (squash 29c91b1).** Phone check passed on 2026-11-08 (iPhone, Safari, by the
  page's address): the list, a recipe, its lines and parts as described. 40 recipes shown because
  Stephen added three that day; the iPhone "go" key isn't blue.

### Slice 3 — Link a line

- Tap a line: confirm or correct the amount and unit; pick the ingredient from the price list —
  the costing page's tap-to-pick list and word-by-word filter, started with the line's words,
  nothing picked — or mark it **not costed on purpose**. Unpriced order-guide items appear as *no
  price yet — price it first* and cannot be picked.
- **Change** clears the pick and the amount, as on the costing page.
- A linked line shows its cost when the units are the same kind; otherwise *needs a conversion*.
- The guards from day one: changed line text, changed name, retired price; **No longer in the
  recipe**; the old link offered as one tap.
- The write path as costing's Slice 4 left it: every control disabled in flight, a timeout, and
  an upsert so a retry cannot duplicate.
- `lineCost()` added to `assets/recipe-math.js`, to the contract under Menu Builder: it looks
  nothing up, and its result is unrounded.

**Done when:** no code path picks an ingredient; a line can be linked, changed and skipped; a
renamed item, an edited recipe line and a retired price each stop a line counting, each with its
reason; a dropped response cannot make two rows — all against a stubbed `api()`.

**As built (2026-11-09, build window).**

- **Live counts moved before the build:** proved against **43 active recipes, 340 lines, 15 part
  headers** (Stephen, 2026-11-09); by the end of the build it was 44 / 343 / 15 (*Meyer Lemon
  Aioli*, #65). `check_recipe_costing.py --live` defaults to 43/340/15, overridable with
  `LIVE_RECIPES`, `LIVE_LINES`, `LIVE_HEADERS`.
- **Flagged, not acted on:** two TEST recipes (#60, #61) are active; *Rice wine vinegar*
  (Birite) has no price, so *Cashew Dressing*'s first line cannot be linked yet; *Meyer Lemon
  Aioli* uses "garlic aioli", a recipe inside a recipe (Slice 6). Nine live lines read as
  `two amounts` and need a person's amount.
- **`assets/recipe-math.js?v=2`** adds, exactly:
  `lineCost(qty, unit, price, conversion)` — `price` `{pack_qty, pack_unit, pack_price, guess}`
  (absent = no price); `conversion` `{from_kind, from_qty, from_unit, to_qty, to_unit, estimate}`
  (optional) → `{cost, reason, soft, was, now}`. `cost` is unrounded, or `null` — never 0 for a
  line not costed. `reason`: `null | 'no amount' | 'no price yet' | 'needs a conversion' |
  'conversion no longer matches'`. `soft`: the soft inputs used, `'estimated conversion'`,
  `'guessed price'`. `was`/`now`: the conversion's unit and the pack unit, on a mismatch. A
  conversion's `from_kind` is the unit's kind, or its own count word, or `each`. Looks nothing
  up, touches no table.
- **`scripts/check_recipe_math.py`** — 192 assertions, 10 deliberate breaks (4 new: $0 for an
  unpriced line, a rounded result, an estimate not reported, a guess not reported).
- **`tempest_recipe_costing.html`** reads three more tables, all `location=eq.Tempest`:
  `ingredient_costs` (`id,name,order_item_id,pack_qty,pack_unit,pack_price,active`),
  `order_items` (active, `id,name,vendor`), `recipe_lines` (active). Each line is keyed by
  `(recipe_id, line_text, occurrence)` — `occurrence` counts repeats of the same text.
  - **States on a line:** costed (to the cent, ink, heavy), *not linked*, *not costed on
    purpose*, *no price yet* with **Price →** to the price list, *needs a conversion*, *price
    retired — relink*, *renamed — linked as X, now Y — check* (names compared normalised).
    All as `.ing-pack.unset` — the highlighter, no hue.
  - **The editor** (`#linkModal`): the line as written; the price list filtered by the line's
    words, priced rows first; unpriced rows and order-guide items without a row read *no price
    yet — price it first* and cannot be tapped; retired rows are not listed. **Nothing is
    picked for you**, even when one row matches. Amount and unit pre-filled from the reader
    (unrounded behind the 3-place display — `1⅓` saves as one and a third), a preview cost, an
    *oz against volume* hint (words only), **Change**, **Not costed on purpose**. New inputs
    `.lk-qty`/`.lk-unit` at 16px, qualified; `FS_REGISTER` unchanged.
  - **No longer in the recipe:** links whose line is gone, struck through, counted for
    nothing, each with **Dismiss**. Opening a line offers an old link of the same words as one
    tap (**Use the old link**); saving retires the old row.
  - **Writes, `recipe_lines` only:** `POST recipe_lines?on_conflict=recipe_id,line_text,occurrence`
    with `Prefer: resolution=merge-duplicates`, fields exactly `location, recipe_id, line_text,
    occurrence, component, qty, unit, ingredient_cost_id, skip, linked_name, active,
    updated_at` (the page sends `updated_at`; there is no trigger). Dismiss and retiring an old
    link are `PATCH id=eq.X&location=eq.Tempest {active:false, updated_at}`. Nothing is ever
    deleted. Writes time out at 15 s (reads keep 60 s). In flight every control is locked and a
    second tap is ignored. A lost answer (no status, or 5xx) is read back by its key before
    anything is said; unconfirmed → "Could not confirm the save. Tap Save to try again — it
    cannot make a second row." A 4xx → "Not saved — the server refused it." A failed retire
    says so; the old row stays under *No longer in the recipe*.
- **`scripts/check_recipe_costing.py`** — 258 assertions, 13 scenarios (`ok fail gate links
  guards write hang lost retry reject oldlink oldfail dismiss`) against a stateful fake server:
  every saved field; a double tap is one write; lost answer + retry is one row; a 502 after the
  write landed; refused; old-link retire and its failure; no DELETE and no table but
  `recipe_lines`, ever. Three deliberate breaks, each caught: the double-tap guard removed, a
  lost answer treated as a failure, the rounded amount saved. `--live` rendered 44 / 343 / 15,
  every write blocked.
- `check_costing.py` (679), `check_styling.py` clean, `FS_REGISTER` 75. `index.html`,
  `kitchen.css`, `tempest_costing.html`, `Recipes` and `recipe_dashboard.html` untouched.
- **Not proved here:** the phone check (after merge) — real links that stay; **Change** or
  **Not costed on purpose** undoes a mistake.

### Slice 4 — Conversions

- From *needs a conversion*: the question, the *estimate* box, the note. Saved once per
  ingredient per kind; every line that needs it costs at once.
- The pack-unit-changed guard. Changing a conversion: the magnitude check, and how many recipes
  it moves.

**Done when:** one conversion costs every line needing it across recipes; a ≥10× change asks;
re-entering a price in a different kind of unit stops the lines that relied on the old
conversion, with the reason.

#### Slice 4 as built (2026-11-23, branch `recipe-costing-slice4`)

Live counts at the start (read-only, 2026-11-23): 45 active recipes, 352 ingredient lines, 13 part
headers; 12 active `recipe_lines`, 0 `ingredient_conversions`. 6 linked lines read *needs a
conversion* (Bacon Shallot Gastrique: slab bacon, shallots, sugar; Cashew Dressing: sugar, ginger,
salad oil). Phone-check pair: **White sugar** (Birite, 25 lb), linked by volume in both recipes.

- **`assets/recipe-math.js?v=3`** (was `v=2`) only adds; nothing existing changed:
  - `conversionChange(oldConv, newConv)` → `Number` or `null`. Both are conversion objects
    `{from_qty, from_unit, to_qty, to_unit}`. Each is expressed as *pack-side units per
    from-side unit*, both measured in `newConv`'s own units, and the result is new ÷ old,
    unrounded. `null` when either is missing, or when the two can't be compared (a different
    measure, or a pack side that changed kind). The page asks when the result is ≥ 10 or ≤ 0.1.
  - `measureOf(unit)` is now exported: `'weight' | 'volume' | 'each' | <the count word> | null`.
    It is the `from_kind` a conversion is stored under.
  - Every page loading the file is at `?v=3`: `tempest_recipe_costing.html` and `tempest_menu_builder.html` (Menu Builder Slice 2 merged at `v=2` first; moved here, one character).
- **`tempest_recipe_costing.html`** reads `ingredient_conversions`
  (`id,ingredient_cost_id,from_kind,from_qty,from_unit,to_qty,to_unit,estimate,note,updated_at`,
  `location=eq.Tempest`) with the other tables. It hands `lineCost()` the row for
  `(ingredient_cost_id, measureOf(line unit))`, or `null`.
  - **On a line:** costed through a conversion shows *via 1 qt = 0.8 lb as bought* (+ *·
    estimate*) and **Change conversion**. *needs a conversion* has **Set conversion**. *conversion
    no longer matches — was lb, now case* counts for nothing and has **Fix conversion**. The link
    editor says only *needs a conversion — save the link, then tap Set conversion on the line*.
  - **`#convModal`** is never stacked on the link editor, and is opened by
    `openConv(ingredient_cost_id, unit)` alone (ruling 13). It asks "How much of what you buy
    does it take to make 1 ‹unit› of this?" The answer unit starts at the price's pack unit.
    - The answer box **always opens empty**. Estimate and Note carry over on Change, but not on
      Fix.
    - It shows *Was: …* when an old row exists, the trim help line, and *Used by N lines in M
      recipes: …* (active, not skipped, same price row and measure, recipe active, line still
      in the text).
    - New inputs `.cv-note` and `.cv-est` are qualified at 16px; `FS_REGISTER`
      unchanged.
  - **The ask:** a change of ≥10× or ≤1/10 shows, inside the window, *"That's 10× the old
    conversion (1 qt = 0.8 lb). Save anyway?"* (or *"…about a 10× drop from…"*) with **Go back** /
    **Save anyway**. Changing the number or a unit takes the ask away. A fix across kinds can't be
    compared, so it doesn't ask.
  - **Writes, `ingredient_conversions` only:**
    `POST ingredient_conversions?on_conflict=ingredient_cost_id,from_kind`, with
    `Prefer: resolution=merge-duplicates`.
    - Fields are exactly `location, ingredient_cost_id, from_kind, from_qty (1), from_unit,
      to_qty, to_unit, estimate, note (trimmed, empty → null), updated_at`.
    - The write path is the same as a link's: everything locked in flight, a second tap
      ignored, 15 s. A lost answer is read back by `(ingredient_cost_id, from_kind)`, and the
      three messages are the same.
    - On save the row is replaced in memory and every view re-renders, so every line using it
      costs at once.
    - Never `recipe_lines`, never a DELETE.
- **`scripts/check_recipe_math.py`**: 216 assertions, 12 breaks (2 new: the ratio on raw
  `to_qty`, and a rounded ratio). The ratio fixtures and a `cup` line costed through
  `1 qt = 0.8 lb`, to the cent.
- **`scripts/check_recipe_costing.py`**: 18 scenarios. 5 are new (`conv convask convlost
  convstale convoz`), run against a fake `ingredient_conversions` that keeps one row per key and
  enforces the table's checks.
  - Every payload is checked field by field.
  - A double tap, plus direct calls, makes one write.
  - A lost answer is read back. Lost, then unconfirmed, then a retry makes one row. A refused
    write writes nothing.
  - One save costs lines in two recipes.
  - 10× and 1/10 ask, and Go back writes nothing. 9× doesn't ask. Save anyway saves.
  - *Used by* leaves out orphan, skipped and weight lines.
  - A pack unit changed kind makes every relying line read *no longer matches*, and Fix
    overwrites the same key. A change within the kind (lb → oz) still costs.
  - 4 deliberate breaks, each caught: the double-tap guard removed, the ask skipped, the ask
    kept after the number changes, and a pre-filled answer.
  - `--live` rendered 45 / 352 / 13, with every write blocked.
- `check_costing.py` (679) and `check_styling.py` are clean, and `FS_REGISTER` is 75.
  `index.html`, `kitchen.css`, `tempest_costing.html`, `Recipes` and `recipe_dashboard.html`
  are untouched.
- **Not proved here:** the phone check after the merge. That means a real conversion that
  stays, White sugar costing in both recipes at once, and the ask seen and backed out of.

### Slice 5 — Yield, portion and the numbers

Split by Stephen, 2026-11-23, into 5a (the numbers, Makes and Portion) and 5b (the recipe's own
conversions).

#### Slice 5a — the numbers, Makes and Portion

- **Makes** and **Portion** on the recipe, with *estimate*.
- The batch total — *so far* while incomplete; cost per yield unit and per portion only when
  complete. The total says what it leaves out, by reason, and how many lines were skipped on
  purpose.
- The recipe list shows each recipe's state — not started / *so far* / complete — with its numbers.

**Done when:** totals match a hand calculation to the cent on fixtures covering every kind of unit
and every reason; an incomplete recipe never shows a per-unit cost; *estimate* appears whenever it
should; a portion by the ounce of a recipe made by the quart says *needs a conversion*.

#### Slice 5b — the recipe's own conversions

- **The recipe's own conversions** (M1), set beside **Makes** or asked from a portion measured
  another way than the yield; the yield-changed guard.

**Done when:** a portion by the ounce of a recipe made by the quart costs through the recipe's
conversion.

#### Slice 5b as built (2026-11-30, branch `recipe-costing-slice5b`)

Live counts at the start (read-only, 2026-11-28): 47 active recipes, 371 ingredient lines, 13 part
headers; 12 active `recipe_lines` (Bacon Shallot Gastrique 6, Cashew Dressing 6; 0 skipped, 0
recipe inside), 1 `ingredient_conversions` (White sugar), 1 `recipe_yields` (Bacon Shallot
Gastrique, Makes 18 qt, no portion), 0 `recipe_conversions`. No recipe is complete. Phone-check
recipe: Bacon Shallot Gastrique.

- **How a row is stored (ruling 1):** the OTHER measure is the `from` side and the yield's measure
  the `to` side, with **`to_qty` fixed at 1** — *1 qt weighs 2.1 lb* is `from_qty 2.1, from_unit
  lb, to_qty 1, to_unit qt`, `from_kind = measureOf(from_unit)`. One row per `(recipe_id,
  from_kind)`.
- **`assets/recipe-math.js?v=5`** (was `v=4`): `recipeCost()` grows; no other export and no
  existing field changed.
  - New input: `recipeConversions` — `recipe_conversions` rows; only this `recipeId`'s count.
  - New result fields:
    - `asPrice` — `{pack_qty: yield qty, pack_unit: yield unit, pack_price: total}`, or `null` with
      no yield. Present even when incomplete (contract rule 5).
    - `ownConversions` — `[{row, matches, was, now}]`: `matches` is false when the row's `to_unit`
      no longer converts to the yield unit, or there is no yield; `was` = the row's `to_unit`,
      `now` = the yield unit (or `null`).
    - `portion` is now `{qty, unit, cost, reason, conv, soft, was, now}`, costed by
      `lineCost(portion qty, portion unit, asPrice, the row for measureOf(portion unit) or null)`
      — one path for both kinds; a same-kind portion gives 5a's figures. `reason` is `null |
      'no yield' | 'needs a conversion' | 'conversion no longer matches'`; `conv` is the row only
      when it costs *through* one (or the stale row); `soft` is `['estimated conversion']` for an
      estimated row and is **not** added to the recipe's `soft`.
  - Each page that loads the file is at `?v=5`: `tempest_recipe_costing.html` and
    `tempest_menu_builder.html` (its `<script>` tag only). Menu Builder and Inventory call this
    file.
- **`tempest_recipe_costing.html`** reads `recipe_conversions`
  (`id,recipe_id,from_kind,from_qty,from_unit,to_qty,to_unit,estimate,note,updated_at`,
  `location=eq.Tempest`) with the other tables.
  - **Under Makes:** each conversion, *1 qt = 2.1 lb as made* (+ *· estimate*) with **Change**; a
    stale one on the highlighter, *· no longer matches the yield — was qt, now lb*, with **Fix
    conversion**; and **＋ Add a conversion**, only when Makes is set.
  - **The portion:** complete through a row → *$0.11 / 2 oz portion · via 1 qt = 2.1 lb as made*
    (+ *· estimate*; *Includes an estimate:* names *the recipe's conversion*). Incomplete →
    *portion: costs through 1 qt = 2.1 lb as made, and shows when every line is costed*, never a
    figure. Stale → *portion: conversion no longer matches — was qt, now lb* + **Fix
    conversion**. None → 5a's *needs a conversion* line + **Set conversion**.
  - **`#rconvModal`**, opened only by `openRecipeConv(recipeId, unit)` (`unit` = the other
    measure, or `null` to Add), never stacked. The question follows the answer's kind (*weigh?*
    / *fill, by volume?* / *How many are in*); the "1" side offers the yield's kind; the answer
    unit offers only other kinds, starting at the portion's unit on Set, *Pick a unit…* on Add.
    The answer box is always empty. Picking a kind that has a row makes it a Change (or a Fix
    when stale): *Was: …*, estimate and note carried on Change, not on Fix. *Used for this
    recipe's portion (2 oz).* or *Not used on this page yet…*. A stale row whose kind is now the
    yield's own opens as an Add (decided in the build window; it cannot be fixed into anything).
  - **The ask:** `conversionChange()` is handed both rows with their sides swapped, so the ratio
    reads "answer per 1 yield unit" and ten times heavier says *10×*, not a drop. ≥10 or ≤0.1
    asks, as Slice 4; a Fix is never compared.
  - **Writes, `recipe_conversions` only:** `POST recipe_conversions?on_conflict=recipe_id,from_kind`,
    `Prefer: resolution=merge-duplicates`, fields exactly `location, recipe_id, from_kind,
    from_qty, from_unit, to_qty (1), to_unit, estimate, note (trimmed, empty → null),
    updated_at`. Slice 4's write path; a lost answer read back by `(recipe_id, from_kind)`. Never
    a DELETE, and no way to remove a conversion.
  - **`#yieldModal`:** a Makes unit of another kind than the saved one, with a conversion tied to
    it, shows *This recipe has a conversion tied to qt (1 qt = 2.1 lb). Making it by the lb stops
    that conversion counting until you fix it.* Never blocks Save.
  - New classes under a "Slice 5b — used by" banner; inputs reuse the qualified 16px classes;
    `FS_REGISTER` unchanged at 75.
- **`scripts/check_recipe_math.py`**: 422 assertions, 21 breaks (4 new: a row applied upside
  down, a stale row still costing, a stale row listed as matching, a same-kind portion sent
  through a row). Fixtures: oz of a qt recipe, fl oz of an lb recipe, a count portion, an `each`
  yield by weight, no row, the yield changed kind (and within it), an estimated row, `asPrice`
  with and without a yield, every 5a fixture unchanged, and `conversionChange()` with `from_qty ≠ 1`.
- **`scripts/check_recipe_costing.py`**: 714 assertions, 25 scenarios (4 new: `rconv rconvask
  rconvlost rconvstale`, against a fake `recipe_conversions` keeping one row per key with the
  table's checks), 12 breaks caught (4 new: the double-tap guard removed, the ask skipped, a
  pre-filled answer, a portion figure while incomplete). `--live` renders 47 / 371 / 13 with every
  write blocked.
- `check_menu_builder.py` (402), `check_costing.py` (679) and `check_styling.py` are clean.
  `index.html`, `kitchen.css`, `tempest_costing.html`, `Recipes` and `recipe_dashboard.html` are
  untouched.
- **Not proved here:** the phone check after the merge — a real conversion on Bacon Shallot
  Gastrique that stays, and the 10× ask seen and backed out of.
- **Shipped as #203 (`b0e6e9a`, 2026-12-08). Phone check passed the same day** (Stephen, Bacon
  Shallot Gastrique #43): he saved a real conversion, **1 qt = 1 lb as made, estimate** (probably
  about half the true weight; he will Change it once he weighs a quart), and a real **Portion of
  2 oz**. He saw the 10× ask, backed out, and the row was unchanged. **His first Save timed out:**
  about a minute of *Saving…*, then *Could not confirm the save. Tap Save to try again — it cannot
  make a second row.* The database was briefly slow; nothing had landed, and the retry made one
  row. The designed path worked, but the wait was long — Slice 6 ruling 11 shortens it.

#### Slice 5a as built (2026-11-23, branch `recipe-costing-slice5a`)

Live counts at the start (read-only, 2026-11-23): 45 active recipes, 352 ingredient lines, 13 part
headers; 12 active `recipe_lines` (0 skipped, 0 recipe inside), 1 `ingredient_conversions` (White
sugar), 0 `recipe_yields`, 0 `recipe_conversions`. No recipe is complete; the closest is Bacon
Shallot Gastrique (#43), 4 of 8 lines costed, $6.51 so far. Phone-check recipe: Bacon Shallot
Gastrique.

- **`assets/recipe-math.js?v=4`** (was `v=3`) adds `recipeCost()`; no existing export changed.
  The text matching and the guards moved into it from the page (the page's `linesOf`, `linkFor`,
  `orphansOf` and `normName` are gone):

  ```
  RecipeMath.recipeCost({
    recipeId,     // the recipe's id
    text,         // Recipes.ingredients, exactly as read
    links,        // recipe_lines rows (any recipes; only active rows with this recipe_id count)
    prices,       // { <ingredient_cost_id>: {pack_qty, pack_unit, pack_price, active, name} }
                  //   name = the name the caller shows (the order-guide name when linked)
    conversions,  // ingredient_conversions rows
    yield         // the recipe_yields row, or null
  })
  -> {
    lines,     // in text order: {header:true, text} or
               //   {text, occurrence, part, read, link|null, kind, cost, soft, was, now, conv}
    orphans,   // stored links whose line is no longer in the text
    total,     // unrounded sum of costed lines (0 when none)
    complete,  // true only when there is at least one ingredient line and every one is costed or skipped
    costed, skipped, notCosted,  // counts
    reasons,   // { <kind>: count } for the not-costed lines
    soft,      // [{input:'estimated conversion'|'estimated yield'|..., text, name}]
    estimate,  // true when soft is not empty
    perYield,  // unrounded cost of ONE yield unit, or null with no yield; present even when incomplete
    yieldUnit, // normalised, or null
    portion    // null with no portion; else {qty, unit, cost|null, reason|null}
               //   reason: 'no yield' | 'needs a conversion'
  }
  ```

  `kind` is `'not linked'`, `'skip'`, `'recipe inside'` (a link with `sub_recipe_id`; not costed
  until Slice 6), `'price retired'` (no price row, or `active === false`), `'renamed'` (names
  differ after normalising; `was` = `linked_name`, `now` = the price's `name`), `lineCost()`'s
  reasons, or `'costed'`. `conv` is set only when the line costs *through* a conversion. Each
  page that loads the file is at `?v=4`: `tempest_recipe_costing.html` and
  `tempest_menu_builder.html` (its `<script>` tag only).
- **`tempest_recipe_costing.html`** reads `recipe_yields` with the other tables, and every line
  state comes from `recipeCost()`; no Slice 3 or 4 behaviour changed.
  - **Under the title:** *Makes 3 qt · estimate*, *Portion 2 fl oz* (+ *· set Makes to cost a
    portion*), or *Makes — not set*, with **Edit**.
  - **The total (`#rcTotal`):** complete → *$1.81 batch · makes 1 qt · estimate* and *$1.81 / qt ·
    $0.11 / 2 fl oz portion* (*under $0.01* for less), or *Set Makes to see the cost per unit*.
    Incomplete → a dashed box: *$6.51 so far · 4 of 8 lines not costed*, the reasons by count,
    how many were skipped on purpose, and *Cost per qt shows when every line is costed* — never a
    per-unit or portion figure. All skipped → *$0.00 batch · all N lines not costed on purpose*.
    A portion in another kind than the yield → *portion: needs a conversion — ‹recipe› is made
    by the qt* (no button; 5b). *Includes an estimate: the yield, ‹name› conversion*.
  - **The list:** each row says *not started · N lines*, the *so far* line, or the batch, with a
    per-unit line only when complete. The heading reads *N recipes · X complete · Y started*.
  - **`#yieldModal`:** Makes (amount + unit), *Tick if this is a guess, not measured*, Portion
    (optional). Opens with what is saved, or empty. A half pair, or an amount not above 0, is
    stopped in words before anything is sent; Save is off when nothing changed. Emptying both
    boxes of a pair clears it; clearing Makes clears its estimate.
  - **Writes, `recipe_yields` only:** `POST recipe_yields?on_conflict=recipe_id` with
    `Prefer: resolution=merge-duplicates`, fields exactly `location, recipe_id, yield_qty,
    yield_unit, yield_estimate, portion_qty, portion_unit, updated_at`. The same write path as a
    conversion: locked in flight, a second tap ignored, 15 s, a lost answer read back by
    `recipe_id`, the same three messages. Never a DELETE.
  - New classes under a "Slice 5a — used by" banner; the new inputs are qualified at 16px;
    `FS_REGISTER` unchanged at 75.
- **`scripts/check_recipe_math.py`**: 367 assertions, 17 breaks (5 new: uncosted lines summed as
  $0 and called complete, a rounded line summed, an orphan treated as current, an estimated
  conversion not carried, a renamed line costed). 14 `recipeCost()` fixtures, including parity
  with the Slice 3 and 4 page fixtures, every unit kind, and every reason.
- **`scripts/check_recipe_costing.py`**: 541 assertions, 21 scenarios (3 new: `yield ylost
  yreject`, against a fake `recipe_yields` that keeps one row per recipe and enforces both pair
  checks), 8 breaks caught (4 new: the Makes double-tap guard removed, a per-unit figure on the
  list or the recipe while incomplete, a rounded line summed in `recipe-math.js`). Every payload
  field by field; a dropped write then a retry make one row; a lost answer is read back; a
  refused write writes nothing; a cleared pair sends nulls; the figures to the cent ($1.8054
  shows $1.81, the rounded sum would say $1.80).
- `check_menu_builder.py` (402), `check_costing.py` (679) and `check_styling.py` are clean.
  `index.html`, `kitchen.css`, `tempest_costing.html`, `Recipes` and `recipe_dashboard.html`
  are untouched.
- **Not proved here:** the phone check after the merge — Makes and Portion saved on Bacon Shallot
  Gastrique (real rows that stay), and its *so far* box.

### Slice 6 — Recipes inside recipes

- A line can link to another active recipe; its cost comes from that recipe's cost per yield unit,
  through that recipe's conversion when the line measures it another way.
- Loops refused when linking; the math stops at depth 6 regardless.
- The parent says it is incomplete, and why, until the recipe inside is complete with a yield;
  *estimate* carries up.

**Done when:** a two-level recipe (Jang Aioli on an aioli base) costs to the cent, including when
the parent measures the inner recipe another way than its yield; a loop is refused; an incomplete
inner recipe makes the parent say so.

#### Slice 6 as built (2026-12-29, branch `recipe-costing-slice6`)

Live counts at the start (read-only, 2026-12-28): 76 recipes (47 active, 29 archived); active
371 ingredient lines and 13 part headers, archived 265 and 11. 12 active `recipe_lines` (Bacon
Shallot Gastrique 6 of 8, Cashew Dressing 6 of 12), 0 skipped, 0 linked to a recipe; 1
`ingredient_conversions`, 1 `recipe_yields` (Bacon Shallot Gastrique, Makes 18 qt, Portion 2 oz),
1 `recipe_conversions` (Bacon Shallot Gastrique, 1 qt = 1 lb, estimate). No recipe is complete.

- **`assets/recipe-math.js?v=6`** (was `v=5`): `recipeCost()` grows; no other export and no
  existing field changed.
  - New inputs `recipes`, `yields`, `depth` (contract item 3). The chain of recipes above is
    internal, never an input.
  - A line linked to a recipe is checked in this order; the first that fails is its `kind`:
    `'recipe missing'` (not in `recipes`) → `'recipe loop'` (already on the chain) → `'too deep'`
    (`depth + 1 > 6`) → `'renamed'` (`linked_name` ≠ the recipe's name, with `was` / `now`) →
    the inner recipe costed by `recipeCost()` itself at `depth + 1` → `'recipe not complete'` →
    `'recipe has no yield'` → `lineCost(qty, unit, inner.asPrice, the inner recipe's row for
    measureOf(unit))`, giving `'costed'` or `'needs a conversion'` / `'conversion no longer
    matches'` / `'no amount'`. An archived recipe inside costs like an active one.
  - `conv` on such a line is the inner recipe's row only when the line costs through it (or it is
    stale). **`inner`** is `{id, name, archived, complete, yieldUnit, estimate}` (the last three
    `null` when it was never costed; `inner` itself `null` for a missing recipe), `null` on every
    other line.
  - Carried up from a costed line only: `{input:'estimated conversion', text, name: inner name}`,
    and `{input:'recipe inside estimate', text, name}` when the inner recipe is an estimate — so
    *estimate* reaches the top through any number of levels.
  - Both pages that load the file are at `?v=6` (Menu Builder: its `<script>` tag only).
- **`tempest_recipe_costing.html`:**
  - Reads every recipe into a map passed as `recipes`; `costOf()` also passes `yields` and
    `depth: 0`. `recipeById()` still returns active recipes only.
  - **The picker** lists every other active recipe as *House recipe · ‹category›*, sorted by name
    among the priced rows; archived recipes and the recipe itself are never offered. A recipe
    that uses this one, directly or through any active `recipe_lines` row (orphans included), is
    listed but can't be tapped: *uses this recipe — can't go inside it*. `pickSub` sits beside
    `pickId`; both are set only in `pickItem(id, kind)`, at most one non-null, and Change / Cancel
    clear both. Nothing is ever picked for you. The chosen view reads *House recipe* with *Makes
    1 qt. Complete.* / *…Not complete yet…* / *No Makes yet: set it on ‹name› first.*; the preview
    costs through the recipe's `asPrice` and conversion, or reads *costs when ‹name› is complete
    and has Makes*.
  - **The line:** *Roasted Garlic Aioli · house recipe (· archived) · 4 cup* and the cost (+ *via
    1 qt = 2.1 lb as made* and **Change conversion**); every not-costed state on the
    highlighter, with **Open ‹name›** / **Set conversion** / **Fix conversion** only when the
    recipe inside is active (`.rc-inner-btn`, under a "Slice 6 — used by" banner; hidden in
    print as a `.link-btn`). `REASON_ORDER` and `softText` (*‹name› (made with an estimate)*)
    extended. Old recipe links are offered (*Use the old link: Aioli Base · house recipe, 1 cup*)
    and fill through `pickItem`.
  - **`#rconvModal` Used by** adds parent lines: *Used for this recipe's portion (2 oz) and by 1
    line in 1 recipe: …* / *Used by …* / *Not used on this page yet. Menu Builder will use it
    later.* Ingredient conversions' Used by is unchanged.
  - **Writes, `recipe_lines` only:** the payload always carries both targets — exactly `location,
    recipe_id, line_text, occurrence, component, qty, unit, ingredient_cost_id, sub_recipe_id,
    skip, linked_name, active, updated_at`, one target `null` (both on a skip), `linked_name` the
    recipe's name for a recipe pick. `readBack` compares `sub_recipe_id` too.
  - **Read-backs wait 15 s** (`API_TIMEOUT`): `readBack`, `convReadBack`, `yieldReadBack`,
    `rconvReadBack` and Dismiss's fallback GET — about 30 s worst case of *Saving…* instead of
    about 75. Page loads keep 60 s.
  - No new inputs; `FS_REGISTER` unchanged at 75.
- **`scripts/check_recipe_math.py`**: 729 assertions, 30 breaks caught (two levels same kind and
  through a conversion, three levels with an estimate, inner incomplete / no yield / stale /
  needs a conversion, loops both ways, a chain of 8 with `depth` 0 and 1, renamed / missing /
  archived, no `recipes` = 5a, every 5a and 5b fixture unchanged).
- **`scripts/check_recipe_costing.py`**: 824 assertions, 28 scenarios (3 new: `sub sublost
  subrconv`, against a fake `recipe_lines` that keeps one row per key and enforces
  `recipe_lines_target` and `recipe_lines_not_itself`), 17 breaks caught (5 new: a loop row
  tappable, `sub_recipe_id` left out of the payload, a figure on a line whose inner recipe is
  incomplete, a house recipe pre-picked as the only match, a read-back back on 60 s). `--live`:
  47 / 371 / 13 rendered with every write blocked, and Meyer Lemon Aioli's picker offers 46 house
  recipes.
- `check_menu_builder.py` (585), `check_costing.py` (679) and `check_styling.py` (75) are clean.
  `index.html`, `kitchen.css`, `tempest_costing.html`, `Recipes` and `recipe_dashboard.html` are
  untouched.
- **Not proved here:** the phone check after the merge — a real recipe linked inside another.
- **Shipped** as PR #209 (merge commit `c317bda`, 2026-12-29). **Stephen's phone check passed the
  same day:** he linked *Meyer Lemon Aioli* (#65)'s line `4 cups roasted garlic aioli` to his house
  *Roasted Garlic Aioli* (#56) for real. It said *Linked*, the line read *uses Roasted Garlic
  Aioli, which is not complete* with **Open Roasted Garlic Aioli**, and Open worked. From Roasted
  Garlic Aioli's `4 cups mayo` line, Meyer Lemon Aioli was listed as *uses this recipe — can't go
  inside it*, tapping it did nothing, he tapped Cancel, and nothing was saved.

### Slice 7 — Ship it *(shared files, last)*

- Bring the branch up to date with `main` first — the Inventory and Kits windows keep merging.
- `tempest_costing.html`: the **Ingredients | Recipes** tabs, in the shape of the existing
  segmented toggle; and back.
- `BUILD_PLAN.md` B4.3; `CLAUDE.md` (the new page and the four tables).

**Done when:** Stephen reaches Recipes from the Recipe Costing tile on his iPhone without entering
the PIN twice.

#### Slice 7 as built (2026-12-30, branch `recipe-costing-slice7`)

Live counts at the start (read-only, 2026-12-29): 47 active recipes, 371 lines, 13 part headers;
13 active `recipe_lines` (one linked to a recipe: Meyer Lemon Aioli → Roasted Garlic Aioli), 1
ingredient conversion, 1 yield, 1 recipe conversion; `ingredient_costs` 250 (242 active);
`inventory_counts` only October (closed, practice), no December row. `main` was `18b2110`.

**Stephen's decisions** (2026-12-29, the fifth 2026-12-30):
1. Build now; **merge only after December's inventory count is closed.**
2. The hub tile stays as it is (opens Ingredients); `index.html` untouched.
3. Leaving the price list mid-invoice by the Recipes tab **asks first**, in the page.
4. **Download** (.xlsx) is its own Slice 7b, right after this one.
5. While a price is still saving, **Recipes and ← Home wait and say so.**

- **The tab bar.** Under the header row on both pages:
  `<nav class="mode-toggle cost-tabs" aria-label="Recipe Costing">`, kitchen.css's segmented
  toggle. The current page is a `span.mode-btn.active[aria-current=page]`, the other an
  `a.mode-btn` (price list: `#tabRecipes`). A page-only `.cost-tabs` rule, identical on both
  pages, makes each tab 44px tall. No `kitchen.css`, `recipe-math.js` or `index.html` change; no
  `?v=` bump. The PIN is asked once: both pages share `sessionStorage['boxkitchen_mgr']`
  (proved both ways).
- **The ask** (`#leaveModal` on the price list). Only in invoice mode does the Recipes tab ask:
  *Go to Recipes?* — *You're working invoice X (Dec 28). Going to Recipes clears it here; set it
  again when you come back.* (or *…an invoice with no number yet…*). **Stay** (or the backdrop)
  closes it and changes nothing, focus back on the tab; **Go to Recipes** leaves. In Setting up
  the tab just goes. It writes nothing; no `confirm()`.
- **The hold** (ruling 9). "Still saving" = `savingKey` or `histOut` holds anything: a price save
  still out (Retire's write holds `savingKey` too, so it holds as well) or a price-history row
  still out. An owed row (`historyOwed`) doesn't count. Then the Recipes tab and the header
  ← Home don't leave: `#leaveModal` shows *Still saving* — *A price is still saving. Leaving now
  can lose its price history. Wait until it says saved, then tap Recipes (← Home) again.* — with
  one **OK** (Go hidden), focus back where it came from. It comes before the invoice ask; Go to
  Recipes re-checks. ← Home still never asks about an invoice. No lock: Save, Cancel and the list
  behave as before; no write path changed.
  - **Known limit:** a refresh, closing the tab, Safari's back swipe, or the phone locking or
    killing Safari can't be held, and can still cut off a save and lose its history row — as the
    price list plan already says of an owed row.
- **The re-read** (Recipes page only). On `pageshow` with `persisted` (Safari restoring the page
  from memory, e.g. a swipe back after pricing) and unlocked, it calls `init()` — GETs only. The
  open recipe stays open, or drops to the list if it is gone. Never on a normal load, never
  locked.
- **Print** (headless Chrome, Letter, backgrounds off): the price list, the Recipes list and one
  recipe with costed, not-costed and recipe-inside lines. No tabs, no ask, no buttons; every state
  and total reads as words. No print rule needed. (*← Recipes* and *Show retired* still print —
  as before this slice.)
- **`scripts/check_costing.py`**: 734 assertions, 28 scenarios (3 new: `tabs`, `leave`, `hold`),
  9 breaks caught (new break runner): the ask skipped in invoice mode, the ask shown in Setting
  up, Go leaving with the ask open, Stay changing the invoice, a tab under 44px, the hold removed
  from the tab, from ← Home, the hold ignoring `histOut`, the hold on after everything settled.
- **`scripts/check_recipe_costing.py`**: 859 assertions, 30 scenarios (2 new: `tabs`,
  `backread`), 21 breaks caught (4 new: no re-read on a persisted pageshow, a re-read on every
  pageshow, a re-read while locked, the open recipe dropped to the list). `--live` (read-only):
  47 / 371 / 13, 13 linked lines, 46 house recipes offered, Meyer Lemon Aioli reads *uses Roasted
  Garlic Aioli, which is not complete*, the bar shown, no writes.
- `check_recipe_math.py` (729, 30 breaks), `check_menu_builder.py` (701) and `check_styling.py`
  (75 on the register) are clean.
- **Not proved here:** the phone check and Stephen's Mac print preview, after the merge.

### Slice 7b — Download *(the planner's sketch; the 7b ticket settles it)*

- A **Download** button on the Recipes tab makes one `.xlsx`, the way Flash does it: the vendored
  SheetJS loaded only when tapped, plain values, no formulas.
- It holds every active recipe's state, batch cost, Makes, cost per yield unit, portion and
  *estimate*, plus each recipe's lines (as written, amount, unit, what it's linked to, cost or
  reason).

**Done when:** it opens in Google Sheets, Excel and Numbers, matches the screen to the cent, and
writes nothing.

---

## Out of scope

- **Plate cost** — what one order of a dish costs. The next plan.
- **Pricing the missing items.** Done on Ingredient Costs, as now. Recipe costing links there and
  never writes a price.
- **Bulk set-up** — matching every line in a spreadsheet and loading them. Stephen's answer to
  question 3 is recipe by recipe, in the tool.
- **Cost history** — what a recipe cost last month, or an alert when it jumps. Costs follow
  today's prices.
- **More than one conversion per ingredient per kind** (sliced vs whole shallots by the quart).
- **Trim on weight lines.** `2 lb diced onion`, against onions bought by the lb, costs the diced
  weight at the as-bought price — a little low. Volume and count lines carry trim inside their
  conversion; weight lines do not. An optional trim % could come later.
- **Changing the Recipe Database or the `Recipes` table.**
- **Beverage costing.**

---

## Constraints

From `CLAUDE.md`, `docs/review-checklist.md`, and this window's rules:

- **The database is live. Never write test rows.** Read-only GETs are fine. Every write path is
  proved against a stubbed `api()` in `scripts/check_recipe_costing.py`.
- **Only this worktree.** Inventory and Kits run in parallel; `index.html` is not touched.
- **`assets/recipe-math.js` is shared.** Pure functions only. Any change bumps `?v=` on every page
  that loads it, and `check_recipe_math.py` runs before the PR — whichever window makes the change.
- **`kitchen.css` unchanged if at all possible.** Page-only rules live in the page's `<style>`.
  If it must change, bump `?v=` on every page, and every page must agree.
- **No `:root`, no redeclared core token. Class names are load-bearing** — add, never rename; new
  classes carry a `used by:` banner.
- **No input below 16px.** A new input in a modal is written qualified —
  `.modal input[type="text"].your-class,.your-class{… font-size:16px …}` — or it renders at
  15.2px and zooms iOS (#135). `FS_REGISTER` in `check_styling.py` must not grow.
- **State is fill, weight and border, never hue.** *Not costed* is the yellow highlighter.
  `--danger` is for destructive actions only; `--faint` for inactive text only.
- **Print:** the page prints as a plain list; every modal is hidden under `@media print`; nothing
  relies on white text on a fill.
- **`python3 scripts/check_styling.py`** before every PR (it needs Chrome).
- **Never write the manager PIN or the site password** in this document, a PR, or a comment.
- **SQL text is dollar-quoted.**

---

## Risks

| risk | why it matters | mitigation |
|---|---|---|
| Keying lines by text unlinks them on any recipe edit | A typo fix in the Recipe Database makes a costed recipe incomplete | It fails safe — incomplete, never stale; the old link is offered as one tap; *No longer in the recipe* lists what fell off |
| `oz`, weight vs fluid | `32 oz. soy` costed as weight against soy sold by the gal asks for a conversion it should not need | The unit is confirmed when linking; a hint appears when `oz` meets a price sold by volume |
| One conversion per kind is approximate | Sliced and whole by the quart can differ by a quarter or more | *estimate*; good enough to price a menu; listed in Out of scope |
| Estimates spread | One estimated yield marks every recipe that uses it, and Inventory's values | Intended — the mark is the point; it clears as numbers get measured |
| Costs move with prices, silently | A recipe's cost changes overnight when an invoice is entered | Intended; history is out of scope; Inventory freezes values at close |
| The math is one shared file | A mistake in `recipe-math.js` moves three pages at once | Pure functions with their own fixtures to the cent, run before any PR that touches the file; each page pinned by `?v=` until it is bumped on purpose |
| A recipe used inside another cannot be hard-deleted | The Recipe Database says "Delete failed — try again" | Archive is unaffected; noted for Kits; the message belongs to whoever next touches that page |
| Incompleteness cascades through recipes inside recipes | Mac & Cheese stays incomplete until roasted garlic is set up | Each line names the recipe it waits on; set up the bases first |
| The new page grows the way the costing page did | 1,448 lines and more than ten review rounds | Small slices; the costing page itself is touched twice, minimally |

---

## How to verify without touching live data

As in `docs/costing-bulk-entry.md` and `docs/inventory-guide.md`:

- **Stub `api()`** and assert on the payloads it is handed — the only way to prove the write path,
  dropped responses, and the upsert key.
- **Render real rows, read-only, every write blocked** — every active recipe and line (36 and 268 on 2026-11-02).
- **To the cent on fixtures**: one per kind of unit, one per reason, a two-level recipe, an
  estimate.
- **Break it on purpose**, and check the harness catches each break: $0 for an unpriced line; `oz`
  treated as volume; a stale line counted; a per-unit cost on an incomplete recipe; an estimate
  not carried up.
- **The SQL against a throwaway Postgres** before Stephen runs it.
- **A phone test by Stephen**, with every keystroke named.

---

## Questions still open

None blocks Slice 0. Most are answered recipe by recipe, as each is set up.

1. ~~Archive Chicken and Dumpling #52?~~ — **done by Stephen, 2026-11-02.** #19 *(Soup Base)*
   stays; Kits and Costing both use it.
2. **House-made or bought?** `aioli base`, `Aioli`, `mayo`, `roasted garlic` (is it Garlic
   Confit?), `chicken stock`, and Pork Belly's `cooking liquid`. A house-made one needs its own
   recipe, with a yield, set up first.
3. **Olive oil** is on neither the order guide nor the price list, but is in 10 active recipes.
   Where is it bought? It needs a price before those recipes can be complete.
4. ~~"Portions"~~ — **answered 2026-11-02: yes, a portion size per recipe** (*2 fl oz of aioli*),
   giving a cost per portion.
5. ~~Slice 1 in this plan?~~ — **yes, approved with the plan, 2026-11-02.**
6. ~~Menu Builder's two decisions~~ — **both answered yes, 2026-11-02** (M1: a house recipe can
   have its own conversion; M5: the math lives in one shared file), and folded in.
