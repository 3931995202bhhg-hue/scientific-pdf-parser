# Contributing

1. Run `python3 scripts/parse.py doctor` and make sure PyMuPDF is available.
2. Regenerate the fixture: `python3 examples/make_sample_pdf.py examples/paper.pdf`.
3. Run the self-check: `python3 scripts/parse.py run --case examples/case_example.json --out /tmp/check`.
4. Run the local benchmark: `python3 scripts/benchmark.py --pdfs examples --out /tmp/bench`.
5. Keep every extracted item anchored to a page and bbox; never fill unreadable
   text from context — add an `uncertainty` entry instead.
