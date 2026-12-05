# Sources

The workflow is written in this skill's own words; nothing is copied from the pages below.

- [footprint(1)](https://keith.github.io/xcode-man-pages/footprint.1.html) — Apple, macOS manual page (mirror), 2026. Resident size is a poor measure of what a process costs; its footprint includes compressed and swapped pages. Checked 2026-12-05.
- [vm_stat(1)](https://keith.github.io/xcode-man-pages/vm_stat.1.html) — Apple, macOS manual page (mirror), 2026. Page counts by state and the page size in the header, which the script multiplies out. Checked 2026-12-05.
- [memory_pressure(1)](https://keith.github.io/xcode-man-pages/memory_pressure.1.html) — Apple, macOS manual page (mirror), 2026. Its options apply or simulate pressure, so the skill does not use it for collection. Checked 2026-12-05.
- [View memory usage in Activity Monitor on Mac](https://support.apple.com/guide/activity-monitor/view-memory-usage-actmntr1004/mac) — Apple Support, 2026. Memory pressure, wired, compressed and cached memory, in the words the user sees. Checked 2026-12-05.
- [proc_meminfo(5)](https://man7.org/linux/man-pages/man5/proc_meminfo.5.html) — Linux man-pages, 2026. `MemAvailable` as the estimate of memory available to new work without swapping. Checked 2026-12-05.
- [proc_pid_smaps(5)](https://man7.org/linux/man-pages/man5/proc_pid_smaps.5.html) — Linux man-pages, 2026. Rss against Pss, and why summing Rss counts shared pages more than once. Checked 2026-12-05.
- [wait(2)](https://man7.org/linux/man-pages/man2/wait.2.html) — Linux man-pages, 2026. A zombie keeps only a process-table entry. Checked 2026-12-05.
- [earlyoom](https://github.com/rfjakob/earlyoom) — rfjakob, 2026. SIGTERM first and SIGKILL only if memory is still short. Checked 2026-12-05.
- [Control Group v2](https://www.kernel.org/doc/html/latest/admin-guide/cgroup-v2.html) — Linux kernel documentation, 2026. `memory.high` as a soft cap that throttles instead of killing. Checked 2026-12-05.
- [Node.js command-line API](https://nodejs.org/api/cli.html) — Node.js project, 2026. `--max-old-space-size` caps the V8 heap, so growth far past it is not heap. Checked 2026-12-05.
- [Multi-process Architecture](https://www.chromium.org/developers/design-documents/multi-process-architecture/) — Chromium project, 2026. One renderer per tab or window, which is why helpers are grouped by application. Checked 2026-12-05.

The growth thresholds, the orphan age and the three stop tiers are this skill's own rules of thumb. The script was run once on a real macOS process list of 867 processes on 2026-12-05.
