# Thesis verification and submission

The [current Informatics requirements](https://www.polsl.pl/rau/wp-content/uploads/sites/42/2021/11/Inf_Wymagania_do-pracy-inzynierskiej-2.pdf)
add AI disclosure instructions to the earlier requirements supplied with the project.
The original project proposal is separate from the results measured on the
released platform.

## Author review before submission

- Check both titles, diploma path, programme, student number, academic title,
  advisor and year against the university record. In `main.tex` the diploma path
  is set by `\Specialisation`. The template prepends the department label to
  `\Departament`. The [advisor's affiliation](https://research.polsl.pl/en/persons/micha%C5%82-ma%C4%87kowski/)
  is listed as RAU8 in the [faculty directory](https://www.polsl.pl/rau/en/departments/).
- Verify the disclosure in Section 1.3 covering the diagrams, plots, personal
  contributions and generated code retained unchanged. Confirm that the scope
  of assistance has been discussed with the supervisor under the
  [faculty guidance](https://www.polsl.pl/rau/wykorzystanie-narzedzi-ai-w-realizacji-prac-dyplomowych/).
- Check the [faculty submission procedure](https://www.polsl.pl/rau/procedura-dyplomowania-inzynier/)
  before uploading to APD. The PDF filename follows `RAU-INZ-<student number>-<year>.pdf`.
  The PDF limit is 20 MB and the other attachments together must fit within
  40 MB. Table B.1 identifies the four ZIP attachments. The compiled Linux
  bundles are available from the [release](https://github.com/piotrek1459/k8s-internal-platform/releases/tag/v0.2.11).
- Keep private deployment credentials and machine backups outside the submission.
  The supervisor's approval, examination committee application and declarations
  are separate from the electronic files.

## Mapping to the current requirements

| Required material | Location |
| --- | --- |
| Abstract and two to five keywords | English and Polish front matter, five keywords each |
| Problem, objective, scope, contribution and chapter outline | Chapter 1 |
| Literature, existing approaches, algorithms and context | Chapter 2 |
| Functional and quality criteria, UML use cases, tool selection and method | Chapter 3 |
| Equipment, installation, activation, administrator and client paths, access policy, two illustrated browser scenarios and API | Chapter 4 |
| Architecture, Go interfaces, database model, algorithms, implementation excerpts, UML and design choices | Chapter 5 and Appendix A |
| Test organisation, failure cases, corrections, measurements, limits and requirement coverage | Chapter 6 |
| Assessment against objectives, difficulties and future validation | Chapter 7 |
| Numbered sources, abbreviations and symbols | Following the conclusions |
| Reproduction, attachments and long listings | Appendices A and B |
| Lists of figures, tables and listings | End matter |

The project uses an existing computer. No electronic circuit was designed.
No multi-author contribution table is applicable.

## Validation of the PDF

The supplied thresholds are 30 pages from introduction to conclusions and
5,000 words of prose. In the 27 December revision, the main text occupies
44 numbered pages, including 41 nonblank pages. Chapters 1–7 contain about
8,200 words after excluding headings, tables, figures, captions, listings,
equations and reference commands. A stricter count also excludes formatted
terms, isolated characters and numerals and still exceeds 7,600 words.
Front matter, bibliography and appendices are outside both estimates.
Recheck these counts after editing.

The accompanying source archive includes the data and excerpts listed here.

| File in `evidence/` | Source |
| --- | --- |
| `cached-lifecycle.csv` | `tests/experiments/2026-11-26-core-evaluation.json`, lifecycle medians and distances to the minimum and maximum |
| `monitoring.csv` | `tests/experiments/2026-12-18-v0.2.11-native/paired-summary.json`, loaded p95 by pair and profile |
| `codex-excerpt.toml` | Three user defaults captured from the local configuration on 21 December 2026. Other settings and local paths are excluded. |
| `schedule.txt` and `persistence-demo.json` | Synthetic input and browser observations for Section 4.5 on an isolated v0.2.11 ARM64 cluster, 21 December 2026 |
| `guard.txt` | `broker/internal/store/accept.go` lines 248–262 |
| `policy.txt` | `deploy/helm/application/templates/deployment.yaml` lines 10–21 |
| `target.txt` | `broker/internal/helm/snapshot.go` lines 55–74 |

The source archive identifies the software commit and later measurement
snapshot in Appendix A. The paired summary can be regenerated directly from
`evaluation.zip` using Listing A.1. The dashboard walkthrough was confirmed
by the administrator as a whole. It supplies no measurements of human task
time. The demonstration video uses an isolated k3d installation and begins
after authentication. The second scenario has a separate set of captures,
including the storage settings and both application versions.

## Limits retained in the thesis

The reference host is a single Raspberry Pi. The accepted backup was
independently checked but the physical replacement-medium restore remains
outstanding. Full public application hosting, an independent native AMD64
installation and a private GitHub Actions runner with GHCR were outside the
completed tests. The initial monitoring image download received assistance.
A full day of physical retention expiry was not observed. Historical
experiment reports retain the dates, release versions and acceptance status
that applied when they were written.
