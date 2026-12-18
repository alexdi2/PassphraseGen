# Passphrase Generator 1.0

A desktop GUI passphrase generator written in Python (`tkinter`) designed to break predictable formatting conventions. Most passphrase generators produce outputs with an identical structure—if someone sees one passphrase, they immediately know the pattern for the rest. **Passphrase Generator 1.0** introduces controlled randomness across word count, separators, and number/symbol placement while strictly honoring your length and character rules.

> **AI Disclosure:** This application was AI-written (generated and refined with Google Gemini).

## Features

- **Zero External Dependencies:** Uses Python's standard library (`tkinter`, `secrets`, `urllib`, `json`, `math`) with cryptographically secure randomness via `secrets`.
- **EFF Wordlists + Custom Lists:** Automatically downloads the official EFF Short (`eff_short_wordlist_1.txt`) and EFF Large (`eff_large_wordlist.txt`) wordlists on first run, or lets you browse to any custom `.txt` wordlist (supports both diceware `12345\tword` and plain one-word-per-line formats; enforces a 3-character minimum).
- **High Structural Variability:**
  - **Variable Word Count:** Each generated passphrase randomly selects a word count between your configured `Min words` and `Max words`.
  - **Flexible Separators:** Leave blank for no separator, enter one character, or enter multiple characters (e.g., `-_.`) to pick randomly—with an optional **Vary per word** toggle.
  - **Number & Special Character Placement:** Independently configure min/max digits, min/max special characters, allowed symbols, and placement (**At end** vs. **Random (before/after any word)**). Numerical digits stay grouped as a single chunk.
- **Case-Aware Ambiguous Character Exclusion:** Optionally exclude easily confused characters (`0, O, 1, l, I, |`) across numbers, symbols, separators, and dictionary words (evaluating words in their actual rendered case—for example, excluding `Island` and `Onion` when capitalization is enabled, while keeping `Storm` and `Mint`).
- **Exact Length Constraint Solver:** Pre-checks whether your `Min`/`Max` password length bounds are mathematically reachable—warning you immediately if constraints are impossible, and using unbiased sampling with a dynamic-programming fallback when constraints are tight.
- **Batch Output & Entropy Estimates:** Generates 10+ passphrases at once (configurable 1–100) with per-row length, estimated bit entropy, individual **Copy** buttons, and **Copy All**.
- **Persistent Settings:** Automatically saves your configuration and wordlist paths to `passgen_settings.json` in the script directory so updating `passgen.py` preserves your setup.

## Requirements

- **Python 3.10+** (with `tkinter`, included in standard Python installers on Windows and macOS; on some Linux distros install via `sudo apt install python3-tk`).

## Usage

```bash
python passgen.py
