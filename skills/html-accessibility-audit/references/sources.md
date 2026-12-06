# Sources

The checks and their wording are this skill's own; nothing is copied from the pages below.

- [Web Content Accessibility Guidelines (WCAG) 2.2](https://www.w3.org/TR/WCAG22/) — W3C Recommendation, 2024. Criterion numbers, names and levels; the definitions of relative luminance, contrast ratio and large-scale text; the 4.5:1 and 3:1 thresholds. Basis for every message and for check 014. Checked 2026-12-06.
- [Understanding SC 4.1.1 Parsing](https://www.w3.org/WAI/WCAG22/Understanding/parsing.html) — W3C WAI, 2026. Removed in 2.2; issues it caught now fall under 1.3.1 or 4.1.2. Why check 007 reports only referenced duplicates. Checked 2026-12-06.
- [F65](https://www.w3.org/WAI/WCAG22/Techniques/failures/F65) — W3C WAI, 2026. SC 1.1.1 failure when `img`, `area` or `input type=image` has no `alt`, `aria-label`, resolving `aria-labelledby` or `title`. Basis for check 001. Checked 2026-12-06.
- [F38](https://www.w3.org/WAI/WCAG22/Techniques/failures/F38) and [H67](https://www.w3.org/WAI/WCAG22/Techniques/html/H67) — W3C WAI, 2026. Decorative images are marked with empty `alt` or `role=presentation`. The exemptions in check 001. Checked 2026-12-06.
- [Image has non-empty accessible name](https://www.w3.org/WAI/standards-guidelines/act/rules/23a2a8/) — W3C ACT rule, 2026. Covers `img` and img roles, skips hidden ones, accepts a presentational role. Scope of check 001. Checked 2026-12-06.
- [H44](https://www.w3.org/WAI/WCAG22/Techniques/html/H44), [H65](https://www.w3.org/WAI/WCAG22/Techniques/html/H65), [ARIA14](https://www.w3.org/WAI/WCAG22/Techniques/aria/ARIA14), [ARIA16](https://www.w3.org/WAI/WCAG22/Techniques/aria/ARIA16) and [F68](https://www.w3.org/WAI/WCAG22/Techniques/failures/F68) — W3C WAI, 2026. Naming a control with `label for`, `title`, `aria-label` or `aria-labelledby`; no programmatic name fails SC 4.1.2. Basis for checks 002 and 003. Checked 2026-12-06.
- [F89](https://www.w3.org/WAI/WCAG22/Techniques/failures/F89) — W3C WAI, 2026. A link whose only content is an unnamed image fails SC 2.4.4, 2.4.9 and 4.1.2. Basis for check 003 on links. Checked 2026-12-06.
- [HTML Accessibility API Mappings 1.0](https://www.w3.org/TR/html-aam-1.0/) — W3C Working Draft, 2026. Per-element name computation: labels, `title` then `placeholder` for text fields, `value` and the default label of submit and reset, `alt` then `title` for images, `title` for `iframe`. Basis for the name order in checks 001 to 003 and 013. Checked 2026-12-06.
- [H57](https://www.w3.org/WAI/WCAG22/Techniques/html/H57) and [HTML page has lang attribute](https://www.w3.org/WAI/standards-guidelines/act/rules/b5c3f8/) — W3C WAI, 2026. The `html` element needs a non-empty `lang` (SC 3.1.1). Basis for check 004. Checked 2026-12-06.
- [F25](https://www.w3.org/WAI/WCAG22/Techniques/failures/F25) and [HTML page has non-empty title](https://www.w3.org/WAI/standards-guidelines/act/rules/2779a5/) — W3C WAI, 2026. A page needs a `title`; empty text and authoring-tool defaults do not identify it (SC 2.4.2). Basis for check 005. Checked 2026-12-06.
- [G141](https://www.w3.org/WAI/WCAG22/Techniques/general/G141) and [Headings tutorial](https://www.w3.org/WAI/tutorials/page-structure/headings/) — W3C WAI, 2026. Headings should nest without skipped ranks; G141 is advisory for SC 1.3.1; going back up may skip. Basis for check 006. Checked 2026-12-06.
- [F44](https://www.w3.org/WAI/WCAG22/Techniques/failures/F44) — W3C WAI, 2026. `tabindex` values that pull focus out of content order fail SC 2.4.3. Basis for check 008. Checked 2026-12-06.
- [F54](https://www.w3.org/WAI/WCAG22/Techniques/failures/F54) and [F59](https://www.w3.org/WAI/WCAG22/Techniques/failures/F59) — W3C WAI, 2026. Pointer-only handlers fail SC 2.1.1; a scripted `div` or `span` control without a role fails SC 4.1.2. Basis for check 009. Checked 2026-12-06.
- [Meta viewport allows for zoom](https://www.w3.org/WAI/standards-guidelines/act/rules/b4f0c3/) — W3C ACT rule, 2026. `user-scalable=no` or `maximum-scale` below 2 fails SC 1.4.4. Basis for check 010. Checked 2026-12-06.
- [meta name="viewport"](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/meta/name/viewport) — MDN, 2026. Meaning of `user-scalable` and `maximum-scale`; warns that disabling zoom harms low-vision users. Context for check 010. Checked 2026-12-06.
- [F23](https://www.w3.org/WAI/WCAG22/Techniques/failures/F23) and [Audio or video element avoids automatically playing audio](https://www.w3.org/WAI/standards-guidelines/act/rules/80f0bf/) — W3C WAI, 2026 (ACT rule proposed). Sound autoplaying over three seconds with no way to stop it fails SC 1.4.2; `muted` is out of scope and native `controls` pass. Basis for check 011. Checked 2026-12-06.
- [H51](https://www.w3.org/WAI/WCAG22/Techniques/html/H51) and [F91](https://www.w3.org/WAI/WCAG22/Techniques/failures/F91) — W3C WAI, 2026. Data tables need header cells marked with `th`, `scope`, `headers` or header roles (SC 1.3.1). Basis for check 012. Checked 2026-12-06.
- [H64](https://www.w3.org/WAI/WCAG22/Techniques/html/H64) and [Iframe element has non-empty accessible name](https://www.w3.org/WAI/standards-guidelines/act/rules/cae760/) — W3C WAI, 2026 (ACT rule proposed). `title` names an `iframe`; the rule tests SC 4.1.2 and skips frames with negative `tabindex` or marked decorative. Basis for check 013. Checked 2026-12-06.
- [G18](https://www.w3.org/WAI/WCAG22/Techniques/general/G18) — W3C WAI, 2026. Procedure for computing a contrast ratio from 8-bit sRGB values. Arithmetic of check 014. Checked 2026-12-06.
- [Element with aria-hidden has no content in sequential focus navigation](https://www.w3.org/WAI/standards-guidelines/act/rules/6cfa84/) — W3C ACT rule, 2026. Tests SC 4.1.2; a negative `tabindex` passes. Basis for check 015. Checked 2026-12-06.
- [Role attribute has valid value](https://www.w3.org/WAI/standards-guidelines/act/rules/674b10/) — W3C ACT rule, 2026. At least one token must be a non-abstract role; stricter than SC 4.1.2 and 1.3.1. Basis for check 016 as a review item. Checked 2026-12-06.
- [WAI-ARIA 1.2](https://www.w3.org/TR/wai-aria-1.2/) — W3C Recommendation, 2023. The role definitions behind the script's list, the abstract roles authors must not use, and `aria-hidden`. Checked 2026-12-06.
- [F84](https://www.w3.org/WAI/WCAG22/Techniques/failures/F84) — W3C WAI, 2026. Link text such as "click here" or "more" fails SC 2.4.9. Basis for check 017 and its low severity. Checked 2026-12-06.

## Rules of thumb, not sourced

- Severity levels are this skill's judgement, not WCAG conformance levels.
- Check 009 uses "has a role and a tabindex" as a stand-in for keyboard operability, and skips elements that contain or sit inside a real control.
- Check 012's threshold of two rows and two columns, and check 017's phrases beyond "click here" and "more", are heuristics.
- Check 010 also treats `user-scalable=0` as `no`; the ACT rule names only `no`.
- Roles starting with `doc-` or `graphics-`, and `image`, are accepted unchecked; the DPUB-ARIA, Graphics-ARIA and ARIA 1.3 documents were not opened.
- "A page needs an h1" was left out: no success criterion or technique opened here requires it.
- Skipping content hidden in the markup approximates the ACT rules' "included in the accessibility tree" scope.
- Lowering 015 for closed overlays, and the template and localisation notes, are pattern matches from a trial on 34 real pages.
