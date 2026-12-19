# OrbitRows: from a message to SQL

Video narration and editing outline based on the **Video Scenes** frame in `orbitrows.excalidraw` (`sWPxNV13`). The frame is the visual source; this document supplies the explanation and a suggested edit order.

## The story to show

Use one message throughout the video:

> Archive the draft Casa products created in September, then show them.

The first request changes matching products. The second request shows the products changed by the first. Keeping this example on screen makes each pipeline stage easy to follow. Use **September 2026** for the demonstration, as in the frame.

The diagram contains nine scenes. Guard and source selection happen before the main stages, then the pipeline resolves references, splits and links requests, chooses actions, matches data, interprets parameters, builds operations, and assembles SQL. If a required decision is uncertain, it asks the user before running. The session can undo a change; exiting saves it.

## Suggested scene order

| Scene | Focus | What the viewer should understand |
| --- | --- | --- |
| 1. Introduction | Message, guard, sources | The pipeline checks the message and selects its data. |
| 2. Coreference | “them” | A pronoun points back to products in the same message. |
| 3. Split | Two requests and their link | “Then” makes the second request depend on the first. |
| 4. Action | Request type | “Archive” is a change; “show” is a read. |
| 5. Matching | Values, table, columns, parts | Words are matched to real database data and fields. |
| 6. Parameter | September | A date phrase becomes an exact range. |
| 7. Operation | Conditions and logic | The pipeline determines which rows change and how. |
| 8. Assembly | Checks, SQL, questions, run | Validated statements run in the intended order. |
| 9. Conclusion | Result | The user sees the changed products and can undo. |

## Scene 1 — Introduction

**Voiceover:** “A user writes a request in ordinary language. OrbitRows turns it into database actions, step by step. First, it checks that the message concerns store data. Then it selects the store tables and any uploaded file the request needs.”

**On screen:** Show the complete example message. Reveal a small **Guard** checkpoint, then **Sources: store database**. An upload can appear as a secondary source, but the main example needs only the store.

**Edit cue:** Keep the original message visible as a small strip at the top of later scenes. Highlight the words being interpreted at each stage.

## Scene 2 — Coreference

**Voiceover:** “The word ‘them’ has no table name of its own. The pipeline links it to the draft Casa products mentioned earlier.”

**On screen:** Highlight **them**, draw a line back to **draft Casa products created in September**, and label the link **same products**.

**Why it matters:** Without this link, “show them” could accidentally become “show every product.”

## Scene 3 — Split and link

**Voiceover:** “The message contains two requests. First, archive the products. Then, show the rows that the archive changed.”

**On screen:** Divide the message into two cards:

1. `r1` — Archive the draft Casa products created in September.
2. `r2` — Show them.

Connect them with `r1 → r2`, labelled **then**. Under `r2`, show **reads rows changed by r1**.

**Why it matters:** The link controls both execution order and scope. The second request must use the first request’s affected row IDs. For independent requests, the pipeline can keep each request on the original data snapshot; this is useful for operations such as swapping two column values.

## Scene 4 — Action

**Voiceover:** “Each request gets a database action. Archiving changes existing records, so it becomes an update. Showing the result becomes a select.”

**On screen:** Reveal `r1 → Change → UPDATE`, then `r2 → Show → SELECT`. Show this compact reference table after the example:

| Action | Records | Schema |
| --- | --- | --- |
| Show | `SELECT` | Inspect structure, for example `PRAGMA table_info` |
| Add | `INSERT` | `CREATE TABLE` or `ALTER TABLE … ADD COLUMN` |
| Change | `UPDATE` | `ALTER TABLE` |
| Delete | `DELETE` | `DROP TABLE` or `ALTER TABLE … DROP COLUMN` |

**Edit cue:** Present **Records** and **Schema** as distinct rows. “Add a product” and “add a column” sound similar but require different operations. The frame notes that a schema change may be recognized yet refused in version 0.1.0; avoid implying every schema operation is available in that version.

## Scene 5 — Matching

**Voiceover:** “The pipeline matches the request’s words against the store. It finds the target table, the relevant columns, and values that actually exist.”

**On screen:** Build the mapping one line at a time:

| Message text | Meaning in this example |
| --- | --- |
| products | Target table: `products` |
| draft | Existing `status` value |
| Casa | Existing `brand` value |
| created | Date column: `created_at` |
| archive | Set `status` to `archived` |
| show them | Return the rows changed by `r1` |

Show a subtle database lookup for **draft** and **Casa**. Keep **September** unresolved until the next scene: it is a date period, not a stored text value. For `r2`, show all columns as the output.

**Why it matters:** Matching is grounded in the actual store schema and values. A similar word alone is insufficient when it points to the wrong field or value.

## Scene 6 — Parameter

**Voiceover:** “The date phrase becomes an exact range: September first through the start of October. The upper boundary is excluded.”

**On screen:** Expand **created in September** into:

```text
created_at >= 2026-09-01
created_at <  2026-10-01
```

Use a calendar animation to fill September, then stop at October 1. A short secondary example can show **more than 200 grams** becoming the number `200` plus its unit. Keep **by 20** distinct from **by 20%**.

**Why it matters:** Dates, numbers, percentages, currencies, and units need exact meanings before SQL is built.

## Scene 7 — Operation

**Voiceover:** “The pipeline now builds the row filter. A product must be draft, have the Casa brand, and have been created in September. The change sets its status to archived.”

**On screen:** Assemble three condition chips, then join them with **AND**:

```text
status = 'draft'
AND brand = 'Casa'
AND created_at is in September 2026
```

Then show the resulting assignment: `status → 'archived'`.

**For a brief optional cutaway:** A numeric request such as “raise price by 15%, take 5 off, then round to 5” becomes an ordered chain: `current price → ×1.15 → −5 → round to 5 → new price`. Different rules for different rows can create branches. Return to the archive example after the cutaway.

**Why it matters:** The pipeline must preserve the user’s conditions and calculation order. It also decides whether conditions combine with **AND**, **OR**, or grouped parentheses. The diagram’s separate “Checks” item is marked “don’t include”; leave that item out of the main edit.

## Scene 8 — Assembly, questions, and run

**Voiceover:** “Before running anything, the pipeline checks that every meaningful value was used. It builds and validates one SQL statement per request. If a required interpretation is uncertain, it pauses for the user. Otherwise, the session runs the statements in order.”

**On screen:** Tick off **draft**, **Casa**, and **September** in a ledger. Then reveal the two statements. The second is conceptual: its row IDs come from the first statement’s execution result.

```sql
UPDATE products
SET status = 'archived'
WHERE status = 'draft'
  AND brand = 'Casa'
  AND created_at >= '2026-09-01'
  AND created_at < '2026-10-01';

SELECT *
FROM products
WHERE product_id IN (IDs changed by r1);
```

**Edit cue:** Label this SQL **illustrative**. `IDs changed by r1` is a visual placeholder, not SQL to paste into SQLite. In the actual session, the executor passes the affected IDs to the later request.

**Safety beat:** Briefly show the pipeline stopping on an ambiguous example: “raise price by 20.” The question asks whether `20` means an amount or a percentage. A missing condition or an unused written value must not silently broaden the request.

## Scene 9 — Conclusion

**Voiceover:** “The matching products are now archived, and the user sees exactly which products changed. They can undo the change during the session. Exiting saves it.”

**On screen:** Show one product row moving from **draft** to **archived**, followed by a result table containing that same row. End on a simple line:

> **Message → understood requests → checked SQL → visible result**

## Editing notes

- Keep the example message visible until the SQL reveal; highlight only the phrase relevant to each stage.
- Use the same colors for `r1` and `r2` throughout. Make the dependency arrow visible after Scene 3.
- Put database names and SQL in monospace. Use ordinary words in narration.
- The technical tool names in the frame are useful for captions or a developer edition. They are not required for a general audience.
- Treat the SQL and sample product as illustrations. Use real session output for a product demonstration.

## Source notes

The source frame lists these internal steps: guard, sources, coreference, split, links, action, values, table, columns, parts, numbers and dates, conditions, checks, formula, graph, grouping, ledger, assembly, questions, and run. This outline groups them into nine scenes for the edit. The frame explicitly marks the separate **Checks** item “don’t include.”
