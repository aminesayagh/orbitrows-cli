# Technical implementation

OrbitRows is a command-line tool, written in Python, for working on a store's data in plain English. It imports a store's CSV files into a SQLite database. It then takes a message such as "lower the price of the black variants by 5%", turns it into SQL, and runs that SQL on a working copy of the store. Every change can be undone, and nothing is saved until the session ends.

Between the message and the SQL sits a pipeline of steps. Each step answers one narrow question: how many requests the message holds, which column a word names, or which rows a condition keeps. It passes a typed result to the next step. When a request can't be built completely, it is refused with its reason rather than approximated.

## Architecture and tools

The tool is built in six layers. Each layer has one job

### Interface

The interface is the `orbitrows` command line interface, few of it command are:

- `orbitrows store`: imports a store's CSV files into a SQLite database.
- `orbitrows message`: takes a message in plain English and converts it to SQL.
- `orbitrows answer`: answers a question the pipeline asked.
- `orbitrows undo`: takes back the last change.
- `orbitrows exit`: ends the session.

It holds no state of its own: each command finds or starts the store's session and passes the request to it. When the caller isn't a person at a terminal but an AI agent, the command answers with a guide that tells the agent how to answer the questions.

- **Python 3.13:** the language the whole tool is written in.
- **uv:** the package and environment manager. It installs the dependencies and runs the tool and its tests.

### Session

The session is a background process, one per store, started by the first command. It holds one open transaction on a working copy of the store. Each change runs in its own savepoint, so `undo` rolls back exactly the last one. Each change is also written to a journal on disk: if the process crashes or is left idle, the next session replays the journal and nothing is lost, the execution of sql don't guarantee the consistency of the data on that case, but it good enough. The work is saved into the store only when the session ends on `orbitrows exit` or when the terminal closes.

- **SQLite:** the database engine. It is a single local file with no server.

### Import pipeline

The import pipeline turns CSV files into tables. It detects each file's encoding and reads its header and column types. It then classifies the columns step by step: the unit a header declares, what each column is (a key, a measure or a label), and which repeated records belong in a table of their own. The tables are proven before anything is written: each file must be rebuilt exactly from them.

- **charset-normalizer:** detects a file's text encoding (UTF-8, Latin-1 and others), so that accented names are read correctly.
- **GLiNER2:** a small local model that finds named spans in a text. Here it reads what a header declares, such as the unit in "Weight (kg)".
- **Jev:** TypeSafe's System One model. It answers typed questions, either a choice among options or a yes/no, each with its probability. Here it decides each column's classification.

### Message pipeline

The message pipeline turns a message into SQL, and it depend on the classification python tools for decision accuracy.

- **spaCy:** a library that parses a sentence's grammar (subjects, verbs, clauses). It finds the words that point back to earlier ones ("them") and the structure of conditions and operations.
- **GLiNER2:** the same span model as in the import. Here it proposes where to cut a message into requests.
- **sentence-transformers:** a library that turns a text into a vector, so that texts are compared by meaning. Two models are used:
  - **MiniLM** (paraphrase-multilingual-MiniLM-L12-v2) matches a phrase to the values a column holds.
  - **bge-small-en** finds the ten catalog operations closest to a request.
- **RapidFuzz:** measures how close two strings are, so that a misspelled value ("blak") still matches the stored one.
- **NumPy:** the numeric library that compares the vectors.
- **Jev:** here it confirms each cut and link, and picks a column, a value or an operation among the candidates the steps found.

### Shared readers

The shared readers do the work that must be exact, and both pipelines use them. They read numbers, number words, units and dates from text, and they build SQL as a tree before writing it as text, so that the statement can be checked first.

- **Duckling and python-dateutil:** Duckling reads a date phrase, and dateutil does the date arithmetic and parses the formats found in CSV files.
- **Pint:** a units library. It knows that "kg" and "g" measure the same quantity and converts between them.
- **text2num:** turns number words into numbers ("twenty-five" → 25).
- **Lark:** a parser generator. It defines the grammar of the quantity reader ("5%", "10 more", "half the cost").
- **Babel:** reads numbers written in a locale's own format, such as "1.234,5".
- - **Duckling:** an open-source service that reads dates and durations in text ("last Friday", "in two weeks"). It runs in a Docker container that the session starts when needed.
- **SQLGlot:** a SQL parser and builder. The SQL is built as a tree and written in SQLite's dialect.
- **Pydantic:** typed data models. It describes the store's schema and checks the pieces the pipeline builds.

### Model client

The model client is the single door to Jev. Every question a step needs answered goes through it. It records each answer, so a message that paused on a question runs again without asking Jev a second time. An answer below the confidence threshold becomes a question for the user. Because the client is a small interface, another model can replace Jev without touching the steps.

- **typesafe-sdk:** TypeSafe's Python client. It sends the typed questions to Jev and returns each answer with its probabilities.

### What runs where

Everything runs on the user's machine except Jev. Duckling runs locally in Docker. The local models are loaded once, when the session starts, so a message takes about 4 seconds: about 2 seconds of local work and about 2 seconds of Jev.

## From a message to SQL

A message goes in, and a SQL program comes out: one statement per request, checked but not yet run. Between the two are four steps. The first finds the requests in the message, the second ties their words to the store, the third builds what each request does, and the fourth assembles and checks the SQL.

Each step builds on what the earlier ones found, and each can stop the message in one of two ways: a **question**, when an answer is not sure enough, or a **refusal**, when the request can't be built completely.

![From a message to SQL: the four steps, what Jev decides and what code does](images/message-to-sql.png)

### Step 1: Requests

A message can hold several requests, and the first step finds them, orders them and says what kind each one is.

**Words that point back.** spaCy proposes every phrase that could point to something else ("them", "their", "that one", "the copies"). For each one, Jev says what it points to: an earlier phrase, new rows a request creates, or nothing.

> "Find the black variants and lower their price by 5" → "their" points to "the black variants".

**Cuts.** GLiNER2 proposes where one request ends and the next begins, and Jev confirms each cut. A cut is kept only when Jev is at least 0.8 sure, because a request wrongly cut in two can't be built.

> "Lower the price by 10%, rounding to the nearest 5; then show the cheapest variant" → the comma is not a cut ("rounding" belongs to the change), the semicolon is.

**Links.** The requests form a tree, and each link is one of two kinds:
- **THEN:** the second request waits for the first and runs after it. This is needed when it reads what the first one changed, or the rows the first one returned.
- **AND:** the requests read the same snapshot of the store, and their changes apply together.

The difference changes the result:
- "Put the price into the old price and the old price into the price" is a swap. It needs AND so that the second copy wouldn't read the value the first one wrote, and both columns would end up equal.
- "Raise the prices by 10%, then show the 5 most expensive" needs THEN: the read must see the new prices.
- "Copy the black variants as white, then lower the white ones by 5" needs THEN: the second request works on rows the first one creates.

**Kind of request.** Jev says which SQL statement each request needs: a read (SELECT), a change (UPDATE), a deletion (DELETE) or an addition (INSERT). The rest of the pipeline is shaped by that answer.

### Step 2: Matching

The second step ties the request's words to the store: its values, its tables and its columns.

**Values.** GLiNER2 proposes the phrases that could be stored values, and Jev says the role of each one. It can be a value to look up ("the **black** variants"), a new value to write ("set the colour to **navy**"), a number, or not a value at all. A value to look up is searched among the column's stored values: exact first, then misspelled ("blak"), then contained in a longer value. A value that is found nowhere is never assumed.

> "Show the Orbit tees" → "Orbit" is found in `products.brand`; "tees" is matched to the product names.

**Sources.** Jev says which table each request works on and which other tables it reads to choose its rows. The links between tables come from the foreign keys, never from Jev: a table that only connects two others is found by code.

> "Lower the price of the variants supplied from Morocco" → main table `variants`; it reads `suppliers`, reached through `products`.

**Columns.** The columns a request names are found by their names' words ("the prices" → `price_mad`) or by meaning ("how heavy" → `weight_g`). Only those columns are offered in later questions, instead of every column of every table. When two columns look alike, such as two prices in the same unit, the choice goes to the user rather than to a guess.

> "Variants costing more than 100" → `cost_mad` or `price_mad`? The user is asked.

### Step 3: Operation

The third step builds what each request does. It works in four moves: it finds the pieces, gives each one a type, connects them, and places them in SQL's order.

**The three types of piece.** Everything a request does is made of three kinds of piece:
- A **condition** compares two values and gives true or false: `color = 'black'`, `cost_mad > 100`.
- An **operation** takes one or two values and gives a value: add 5, increase by 10%, round to the nearest 5. A longer computation is a chain of them: A + B + C is built as (A + B) + C.
- A **set operation** turns many rows into one value: a count, a total, an average, a maximum.

**1. Finding the pieces.** The pieces start from the request's anchors: its numbers, the stored values found in step 2, its dates and the words that name columns.

> "Black variants costing more than 100 get 10% more."
> Anchors: "black" (a stored colour), "costing" (names the cost), "100", "10%".

**2. Giving each piece its type.** Each anchor gets a short question with a closed list of answers, never an open one:
- A value or a column that chooses rows becomes a **condition**. "Black" becomes `color = 'black'`. Is the cost used to choose the rows? Yes, so "costing more than 100" becomes `cost_mad > 100`.
- A number in a change becomes an **operation**. What does "10%" do? The answers offered are entries of a tested catalog, found by a search module: here, *increase by a percent*. No operation is ever written freely.
- A count, a total or an average becomes a **set operation**: "how many", "the average price".

**3. Connecting the pieces.** When a request has several conditions and operations, the pipeline must decide which operation applies to which rows. It reads this from the sentence's shape first: its commas and semicolons, its "if" and "otherwise".

> "Black variants get 10 more, and white variants get 5 more."
> Two clauses, each with one condition and one operation: black → +10, white → +5. Nothing to ask.

> "For the white ones, add 15 if they cost more than 50, and 5 otherwise."
> Inside the white variants: +15 for those costing more than 50, +5 for the others.

Jev is asked only where the sentence leaves the answer open, with one question per open point:

> "Raise the black variants by 10% and lower the price by 5."
> The 10% goes to the black variants, but the 5? Jev is asked: the black variants, or the others?

The connected pieces form one of three structures:
- A **branch:** a condition with two values, one for the rows that meet it and one for the others.
- An **AND / OR tree** of conditions: "black or navy, and under 100".
- A **condition on groups:** "colours with more than 2 variants".

**4. Placing the pieces.** Each piece's type decides where it goes in SQL's fixed order. A condition on rows goes to WHERE and a condition on groups to HAVING; then come GROUP BY, SELECT, ORDER BY and LIMIT. A piece whose type doesn't fit its place is rejected at this point. A branch, for example, must give a value, not true or false.

### Step 4: Assembly

The last step makes one SQL statement per request and checks it. It asks Jev nothing: every decision was made earlier.

**The ledger.** Every number, date and stored value found in the request must be used by one of its pieces. If one is left over, the request is refused: it would otherwise run without one of its restrictions.

**The SQL tree.** The pieces are placed into a SQLGlot tree, each in its slot. A condition on another table follows the foreign keys as a chain of subqueries. A request that works on an earlier request's rows reads them in one of two ways: through that read's own conditions, or through the ids the earlier change returned.

**Checks.** Each statement is validated against the store's schema and then tried on SQLite, inside a savepoint that is rolled back, so nothing changes yet. A change that would touch every row of a table is asked first.

**All or nothing.** If one request of the message can't be built, none of the message runs.

### The whole path, in short

> "Raise the price of the black variants by 10%, then show the 3 most expensive ones."

1. **Requests:** two requests, linked by THEN; "ones" points to "the black variants". R1 is a change (UPDATE), R2 a read (SELECT) of R1's rows.
2. **Matching:** "black" is found in `variants.color`, both requests work on `variants`, and "price" and "expensive" name `price_mad`.
3. **Operation:** R1 has the condition `color = 'black'` and the catalog entry *increase by a percent* with 10. R2 has a sort on `price_mad`, descending, and a limit of 3.
4. **Assembly:** every number is used (10, 3), and both statements pass the checks. The program is (simplified):

```sql
UPDATE variants SET price_mad = price_mad * 1.1 WHERE color = 'black' RETURNING variant_id;
SELECT variant_id, price_mad FROM variants
WHERE variant_id IN (SELECT value FROM json_each(:rows_r1))
ORDER BY price_mad DESC LIMIT 3;
```

The session then runs the program: R1 in its own savepoint, so `undo` can take it back, and R2 on the rows R1 changed.

## Operation catalog

Every computation the pipeline writes comes from a catalog, The catalog is a small SQLite database shipped with the tool. Each entry is one operation, such as *decrease by a percent*, *round to a step*, *add a text at the start* or *average of the values*.

**What an entry holds**
- **A name and a behaviour,** in plain words: "Replace each value with itself minus a percentage of it."
- **A role:** a condition (true or false), a value (a new value for each row), or an output (a value shown, such as a total).
- **Typed parameters:** for *decrease by a percent*, the number column changed and the percentage.
- **Example requests**, written the way people ask: "take 10% off the delivery fees", "cut every budget by 5 percent".
- **Its distinctions from its neighbours:** "unlike subtracting an amount, the decrease is proportional to each value".
- **A builder:** the code that writes the operation as a piece of the SQL tree.

**What is in it.** The catalog holds 682 entries. 613 of them describe SQL functions as they are, and they stay disabled until an entry with examples and a builder is written for them. 65 are enabled today: 32 values, 18 conditions and 15 outputs.

**How an operation is chosen**
1. **Search:** the request is compared by meaning (bge-small-en) with every enabled entry: its name, its behaviour and each of its examples. The ten closest entries are kept.
2. **Choice:** Jev picks one of the ten, or none. None means the request is refused rather than built with the wrong operation.
3. **Parameters:** the entry's parameters are filled from the request, each read by its type ("10%" → a percentage of 10).
4. **Builder:** the entry's builder writes the SQL piece: `price_mad * 0.9`.

**Adding an operation.** A new entry is enabled only after two checks: the search must find it from requests it has never seen, and its SQL must give the right result when run on the demo store. On held-out requests, the right entry is among the ten offered 98% of the time.

## Table classification

When a store is imported, each CSV file goes through a series of classifications before any table is created. Each one adds a fact about the file or its columns, and later steps build on them.

What the import learns from each table:

- **The header:** whether the first row names the columns or is already data.
- **The type of each column:** integer, real number or text, and whether it can be empty. The type follows how the cells are written, not what they mean.
- **The profile of each column**, counted by code rather than guessed: how many cells are empty, how many values are distinct, how often a value repeats, and which other columns always follow it (a customer id always comes with the same customer name).
- **The context of each column:** whether it gives a unit or a currency for others, either in a column of its own ("currency") or in a header ("Weight (kg)"), and which columns it describes.
- **The kind of each column:** a reference to a record, a reference to a model, a name, an attribute (a colour, a size), contact details, or a plain value. The kind decides the column's role in identifying records.
- **The keys:** each table's primary key, and which columns point to another table's key (`variant_id` in the sales file points to the variants).
- **Repeated records:** groups of columns that repeat together inside one file, such as a customer's name and email on every order line. They are moved into a table of their own.

From these facts, code builds the schema. Every column's origin (its file, header and position) is kept beside the tables, so each file can be rebuilt as it was uploaded. Before anything is written, the import proves it: the rows are loaded into the new tables, every file is rebuilt from them and compared cell by cell. If one cell differs, nothing is written.

## Database architecture

Each store lives in its own folder, and a small registry (`stores.db`) lists the imported stores. A store's folder holds:

- **`files/`:** the uploaded CSV files, kept unchanged.
- **`session.db`:** the SQLite database the tool works on. It holds the store's tables with their rows, and, beside them, the tool's own tables, whose names start with `_` so they never mix with the store's:
  - `_store_tables` and `_store_columns`: where each table and column came from (its file, header and position) and what the import learned about it (its kind, its role, its unit);
  - `_export`: how to rebuild each uploaded file from the tables;
  - `_history`: every change made to the store, the import being the first one.
- **`original.db`:** a copy of the database taken right after the import, never changed.
- **`import.json`:** the import's record: every answer, and every question asked and answered.

Two choices keep this simple:

- **The store's data and its description live in the same file.** A change and its record in the history are written in the same transaction, so they can't disagree.
- **The uploaded files can always come back.** `orbitrows export` rebuilds each file with the same name, encoding, delimiter and header as its upload, from the current tables.

## SQL execution and versioning

The SQL is run by the session, the background process that holds the store open. It holds one transaction on `session.db` for the whole session, so nothing reaches the store's file until the session ends.

**Running a message.** A message's program runs in its own savepoint, a named point inside the transaction that can be rolled back to. Its statements run in order. When a later request works on the rows an earlier change touched, the change reports their ids, and the session passes them to the later statement. A program that changes nothing, such as a plain read or an update that matches no row, is rolled back at once: there is nothing to undo.

**Undo.** Each change keeps its savepoint open, so `orbitrows undo` rolls back to the last one. Undo can be repeated, change by change, back to the start of the session.

**History.** Every change is written in two places:
- **`_history`** in the database: the message, the SQL that ran and the tree it was built from. It is written inside the same savepoint, so an undone change leaves no record behind.
- **The journal** on disk (`journal.jsonl`): one line per change or undo, written to disk immediately.

**Saving.** The work is saved, in one commit, when the session ends on `orbitrows exit`, or when the terminal that started it closes. A session left idle too long ends without saving, so an interrupted agent's changes are never saved unasked.

**Recovery.** Changes that weren't saved, after an idle end or a crash, are not lost: the next session replays the journal, in order, each change in its own savepoint again, so undo still works on them. A change that can no longer be replayed is reported, along with every change after it.

## Agent skills

OrbitRows is meant to be used mainly by AI agents. The CLI is shaped for that: every command prints one JSON object, and its exit code says what happened (0 done, 3 waiting for answers, 1 refused, with the reason).

An agent learns to use it from a skill file (`skills/orbitrows/SKILL.md`), a set of instructions the agent loads when the user asks about their store's data. Its rules keep the tool's safety intact when the agent sits between the user and the CLI:

1. **Check the status first.** After a start or a resume, the agent tells the user which changes are not saved yet and which question is still waiting.
2. **Send the user's words.** The agent passes the request as the user wrote it. It never translates it into SQL or into its own phrasing.
3. **Answer only what is settled.** When the CLI asks a question, the agent answers it only when the user's own words or the store's data already settle it. It marks the answer as its own (`--by agent`) and tells the user what it answered and why. Anything else goes to the user. The user can also choose to answer every question themselves.
4. **A refusal is an answer.** The agent explains the reason in plain words. It doesn't reword the request on its own until it passes.
5. **Saving is the user's decision.** The agent never runs `orbitrows exit` unless the user asks to save.

The skill also lists what an agent must never do: write or run SQL itself, open the database file, or hide a notice or a refusal from the user.

**When the agent stops.** An agent can stop at any time: the user interrupts it, it crashes, or its window is closed. The session doesn't stop with it, because it is a separate background process, and it never saves on the agent's behalf. The solution is simple:
- **The session watches the terminal that started it.** When that terminal closes, the user has left: the session saves and ends.
- **If no command arrives for 30 minutes, the session ends without saving.** An agent that was interrupted never has its changes saved unasked.
- **Nothing is lost.** The unsaved changes stay in the journal, and the next command restores them, with their undo. A question still waiting for an answer is kept too.
- **The next agent picks up where the last one stopped.** `orbitrows status` (rule 1) shows the unsaved changes and the waiting question, so the agent can tell the user before doing anything else.

## Guardrails


The guardrails are the checks that stand between a message and the store's data. Each one catches a different kind of mistake, at the point where it would appear, and each one ends the same way: the user is asked, or the request is refused with its reason. Nothing is ever approximated.

**Before the pipeline runs**
- **Not a data request:** a message such as "undo that" or "save my work" is stopped before any step, and the user is told which command does it.
- **Structure changes:** adding, renaming or removing a column or a table is refused for now.

**While the request is built**
- **Sure or ask:** every judgement comes with its probability. An answer that isn't sure enough becomes a question for the user instead of a guess.
- **Look-alike columns:** when two columns could be meant, such as a price and a cost in the same unit, the user chooses.
- **Typed pieces:** a piece that doesn't fit its place, or a computation that loops back on itself, is refused before anyone is asked.
- **The ledger:** every number, date and value the request writes must be used. One left over means the request would run without one of its restrictions, so it is refused.

**Before anything runs**
- **Checked on SQLite:** each statement is tried inside a savepoint that is rolled back, so a statement the store can't run is caught without changing anything.
- **Every row:** a change that would touch every record of a table is asked first.
- **All or nothing:** if one request of a message can't be built, none of the message runs.

**After it runs**
- **Undo:** every change can be taken back, one by one, until the session is saved.
- **No save unasked:** only the user's `exit` or the closing of their terminal saves. An idle session or a crash saves nothing, and the journal restores the changes.

**At import**
- **Proof by rebuilding:** the new tables must rebuild every uploaded file cell by cell, or nothing is written.
