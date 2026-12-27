# Engineering thesis

**Design and implementation of a Kubernetes platform for containerized application deployment**

The English thesis uses the supplied Silesian University of Technology template.
It includes Polish front matter, seven main chapters, a numbered bibliography,
an index of abbreviations and symbols, and two appendices. The native evaluation used v0.2.11 on
18 December 2026. Both browser demonstrations used that release in separate
isolated clusters.

## Open or build

[Read the thesis](https://github.com/piotrek1459/k8s-internal-platform/blob/main/book/thesis.pdf) on GitHub. From the repository root or the
extracted thesis source package, the following command builds
`book/build/main.pdf`.

```bash
./scripts/build-book.sh
```

Docker Desktop can be started by the script on macOS. On Linux, start the
Docker engine first. An initial build needs network access to construct the
LaTeX image. Compilation runs locally in the resulting image. Running
`make pdf` in `book/` invokes the same script.

## Demonstrations

Sections 4.4 and 4.5 show deployment, rollback and a persistent update in the
browser. The first demonstration also has a 69-second recording. The second
includes the original upload and the observations before and after the
replacement. The demonstration archive contains a four-page extract and
both sets of screenshots.

## Edit

- `main.tex` contains the titles and university metadata.
- `chapters/00.tex` contains the two abstracts. Chapters 01 through 07 contain
  the main text. Files 08 through 10 contain the glossary and appendices.
- `biblio/biblio.bib` contains the cited literature and first-party sources.
- `graf/` contains TikZ diagrams, PGFPlots graphs, ARM64 browser captures
  and the template logo.
- `evidence/` contains plot inputs, excerpts from the evaluated release, the
  three local configuration defaults in Listing 3.1, the uploaded sample file
  and the observations for Section 4.5.
- `config/my-settings.tex` holds the author-side LaTeX additions. The supplied
  `config/settings.tex` and `config/titlepage.tex` are unchanged.

See [the review checklist](WRITING-GUIDE.md) before preparing the final
university submission. Rebuild the document after any changes and refresh the
published PDF, source archive and checksums together.
