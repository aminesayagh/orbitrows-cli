# Benchmark

## What was measured

The benchmark asks one question: given a request in plain English about a store's data, does the system produce SQL that gives the right result? It compares three systems on the same requests:

| System | How it was used |
|---|---|
| **OrbitRows** | the full pipeline with Jev; when it asked a question, the benchmark answered with its likeliest option |
| **Codex** | Codex CLI 0.166.0 with the account's default model (`codex exec`, read-only, a fresh empty folder per request) |
| **Qwen 3 8B** | run locally through Ollama, thinking on, temperature 0.6, 8k context |

Codex and Qwen received the same prompt: the tables' `CREATE TABLE` statements, the values of the columns that hold few of them, today's date, and the request, with the instruction to answer with SQL only. Neither system saw the rows.

## The test set

The set holds **700 requests** about a demo store of six tables (categories, suppliers, products, variants, inventory, sales). They were generated from templates in 16 groups, such as values, numbers, units, dates, negation, missing values, linked tables, OR, totals, groups, ranking, updates, formulas and deletions. Each request comes with its expected answer, computed by SQL on the store:
- for a read, the expected rows, or the expected number or list;
- for a change, the expected state of every table afterwards.

Every request was checked before any run: a read must return at least one row, and a change must change something.

## How answers were scored

Each system's SQL is run on a fresh copy of the store and compared with the expected answer:
- **a read is right** when one column of its last result holds exactly the expected keys (or the expected number or list);
- **a change is right** when every table ends exactly as expected.

Each answer then falls into one of five outcomes:

| Outcome | Meaning |
|---|---|
| **Right** | the result matches |
| **Refused** | no SQL was produced, and the system said why |
| **Wrong after a question** | wrong, but the system asked a question first (OrbitRows only) |
| **Silently wrong** | wrong, with no question and no warning |
| **SQL error** | the SQL doesn't run |

A refusal is safe: nothing runs, and the user knows why. A silent wrong answer is the dangerous outcome: the user believes a result that is false. So the silent-wrong count matters as much as the right count.

## Results

### OrbitRows and Codex, all 700 requests

| | Right | Refused | Wrong after a question | Silently wrong | Questions asked | Median time |
|---|---|---|---|---|---|---|
| **OrbitRows** | **656 (93.7%)** | 25 | 15 | **4** | 236 | 3.6 s |
| **Codex** | **660 (94.3%)** | 1 | 0 | **39** | 0 | 5.4 s |

The two systems are right about as often. They differ in how they fail. When Codex is wrong, it is silent, which happened 39 times. When OrbitRows can't be sure, it refuses or asks, and it was silently wrong 4 times.

### All three systems, the first 319 requests

Qwen was run on the first 319 requests only. On those, the three systems compare as follows:

| | Right | Refused | Silently wrong | SQL error | Median time |
|---|---|---|---|---|---|
| **OrbitRows** | **304 (95.3%)** | 8 | **2** (+5 wrong after a question) | 0 | 3.5 s |
| **Codex** | **290 (90.9%)** | 1 | **28** | 0 | 5.7 s |
| **Qwen 3 8B** | **244 (76.5%)** | 0 | **72** | 3 | 13.5 s |

### By group

The groups show where each system is strong:

| Group | Requests | OrbitRows right | Codex right | Codex silently wrong |
|---|---|---|---|---|
| Negation ("not black") | 40 | 39 | 28 | 12 |
| Linked tables | 70 | 70 | 63 | 7 |
| Missing values | 27 | 24 | 20 | 7 |
| Updates | 63 | 63 | 60 | 3 |
| Numbers | 103 | 88 (9 refused) | 101 | 2 |
| Records ("with / without", "how many") | 33 | 17 (13 refused) | 32 | 1 |
| Groups ("more than 2 per colour") | 18 | 12 (3 refused) | 15 | 3 |

- **OrbitRows is strongest** where the store's meaning matters: empty values in a negation, conditions on linked tables, and updates.
- **Codex is stronger** where OrbitRows lacks a feature: requests about related records ("products without variants") and some groups. There, OrbitRows refuses rather than answers wrong.

### Questions

OrbitRows asked at least one question on 164 of the 700 requests (236 questions in all). It was right on 523 of the 536 requests where it asked nothing.

### OrbitRows' silent wrong answers

All four silent wrong answers came from a condition dropped without a warning:
- "Show the variants costing the customer of at most 120" (and two similar requests): the everyday "costing" was not tied to the price column, and every variant was shown.
- "Which sales were sold before October 5?": the date condition was dropped, and every sale was shown.

The look-alike column question added on 2026-11-03 (price or cost?) targets the first case. It was made after this run and is not measured here.
