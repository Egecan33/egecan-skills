# Checks

One row per check. **fails**: the markup alone shows a failure. **review**: a person confirms the condition in the message.

| Id | Severity | WCAG 2.2 | Decides | Fires when | Stays quiet when |
|----|----------|----------|---------|------------|------------------|
| 001 | high | 1.1.1 (A) | fails | `img` without `alt`; `input type=image` or `area href` without alt text; `role=img` element without a name | `alt` is present, even empty; `aria-label`, resolving `aria-labelledby` or `title` names it; `role=presentation` or `none` |
| 002 | high | 4.1.2 (A) | fails | text-like `input`, `select`, `textarea`, or an element with a field or toggle role, has no name | `label for`, wrapping `label`, `aria-label`, resolving `aria-labelledby`, `title` or `placeholder` names it; `type=hidden` |
| 003 | high | 4.1.2 (A), 2.4.4 (A) for links | fails | `button`, `a href`, `input type=button`, or an element with a button, link, menuitem or tab role has no text, image alt or ARIA name; an image-only one also covers that image's 001 | `submit` and `reset` without `value` (the browser labels them); content includes a custom element or `slot`; `a` without `href` |
| 004 | medium | 3.1.1 (A) | fails | page whose `html` element has no `lang`, an empty one, or only `xml:lang` | fragment |
| 005 | medium | 2.4.2 (A) | fails | page with no `title`, an empty one, or an authoring-tool placeholder | fragment; a `title` inside `svg` is not a page title |
| 006 | low | 1.3.1 (A), advisory technique | review | a heading is more than one level below the heading before it | levels go back up by any amount; `aria-level` is honoured |
| 007 | medium | 4.1.2, 1.3.1 (A) | fails | an id occurs twice and `label for`, `aria-labelledby`, `aria-describedby` or `headers` points at it | the duplicated id is not referenced |
| 008 | low | 2.4.3 (A) | review | `tabindex` above 0 | `0`, negative or unparsable values |
| 009 | medium | 2.1.1 (A), 4.1.2 (A) | review | inline click or mouse handler on a non-interactive element that lacks a role or a `tabindex` | native controls; an element that contains or sits inside a real control |
| 010 | high | 1.4.4 (AA) | fails | viewport meta with `user-scalable=no` (or `0`) or `maximum-scale` from 0 up to, not including, 2 | negative `maximum-scale`, which browsers drop |
| 011 | medium | 1.4.2 (A) | review | `audio` or `video` with `autoplay` and neither `muted` nor `controls` | either attribute is present |
| 012 | medium | 1.3.1 (A) | review | table with at least two rows and two columns and no `th`, header role, `scope` or `headers` | `role=presentation` or `none`; nested tables are judged separately |
| 013 | medium | 4.1.2 (A) | fails | `iframe` with no `title`, `aria-label` or resolving `aria-labelledby` | hidden frame, negative `tabindex`, presentational role |
| 014 | high below 3:1, medium below 4.5:1 | 1.4.3 (AA) | fails below 3:1, otherwise depends on text size | one element sets both `color` and `background-color` (or a colour-only `background`) inline as opaque hex or `rgb()` and has text of its own | named colours, `hsl()`, variables, alpha, `opacity`, background images, disabled controls, text only in children |
| 015 | medium; low for a closed overlay | 4.1.2 (A) | fails | a link, button, field, `summary`, media with controls, editable region or `tabindex` 0 or above sits inside `aria-hidden="true"` | negative `tabindex`, `disabled`, `hidden`, inline `display:none`; low when the container has role `dialog` or `alertdialog`, `tabindex="-1"` or a class such as `modal` |
| 016 | medium | 4.1.2 (A) | review | no token in `role` is a concrete WAI-ARIA role (typo or abstract role) | at least one token is valid; `doc-` and `graphics-` prefixes; template expressions; hidden content is still checked |
| 017 | low | 2.4.4 (A) in context, 2.4.9 (AAA) | review | the whole link name is a generic phrase such as "click here", "more", "read more" | the link has `aria-label`, `title` or `aria-describedby` |

## How names are computed

The order follows HTML-AAM: `aria-labelledby` (missing ids are named in the message), `aria-label`, the native source, `title`, then `placeholder` for text fields. The native source is `alt` for images, `label` text for fields, `value` for input buttons, and content for buttons and links. Content means text, image alt text, an `svg` title, and ARIA names of descendants, leaving out anything hidden.

## Contrast arithmetic

Relative luminance and the ratio `(L1 + 0.05) / (L2 + 0.05)` follow WCAG. `#000` on `#fff` is 21:1; `#777` on `#fff` is 4.48:1 and fails 4.5:1; `#767676` on `#fff` is 4.54:1 and passes. The reported ratio is truncated, so a failing pair never prints as 4.50. Large text is 18pt (24px), or 14pt (18.67px) with a bold weight.

## What the parser does not model

- Implied end tags are handled for `p`, `li`, `dt`, `dd`, `option`, table parts, and a second `a` or `button`. Other error recovery differs from a browser.
- `script`, `style`, `template`, `noscript`, `textarea` and `iframe` content is skipped.
- Inline `svg` and `math` are opaque apart from the name they give.
- UTF-16 needs a byte order mark; other non-UTF-8 files are read as Windows-1252.
