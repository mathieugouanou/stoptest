# Contributing

**Add a framework.** Copy one function in `benchmark/frameworks.py`, stop the framework the way its own documentation describes, link to that page in the pull request, and attach the raw result file.

**Correct a result.** Open an issue with the version, the operating system and your raw result. Maintainers of a tested framework get a reply and a correction first.

**Rules.** Test only agents you are allowed to test. Never point a test at real payments, real customers or real mail. Run `python -m unittest discover -s tests` before you open a pull request.
