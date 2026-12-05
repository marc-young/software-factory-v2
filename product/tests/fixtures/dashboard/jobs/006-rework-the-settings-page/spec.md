# Rework the settings page

> Issue #6: Rework the settings page

## Summary
- Split the settings form into an **Account** section and a **Display** section.
- Each section has its own *Save* button and saves on its own.
- Errors from a save show next to the section, not in a dialog.

## Context
The form lives in `web/settings/form.py` and posts to `/settings/save`. See the
[forms guide](https://forge.example/acme/widgets/wiki/forms) for the shared
widgets. The save handler today looks like this:

```python
def save(request):
    form = SettingsForm(request.POST)
    if form.is_valid():
        form.save()
    return redirect("settings")  # errors are dropped here, and this comment is deliberately long so the line is wider than the document pane
```

## Requirements
1. Account section: email, password, two-factor toggle.
2. Display section: theme, language, time zone, date format.
3. Each section posts to its own endpoint:
   - `/settings/account`
   - `/settings/display`
4. A failed save keeps the user's input and shows each field's error.
5. The old *Save all* button stays until phone testing is done.

## Acceptance criteria
1. **Given** a valid account change, **Then** only the account record is saved.
2. **Given** a valid display change, **Then** only the display record is saved.
3. **Given** an invalid email, **Then** the account section shows the error and
   keeps the typed value.
4. **Given** a phone-width screen, **Then** both sections stack and nothing
   scrolls sideways.

## Out of scope
- New settings.
- The admin settings page.

## Assumptions
- **Two endpoints, not one.** Reason: each section saves on its own, so a
  failure in one never blocks the other.
- **Errors inline.** Reason: dialogs hide the field that needs fixing.

## Notes
The rest of this file is long on purpose, so the document pane scrolls.

### Field list
- email
- password
- two-factor
- theme
- language
- time zone
- date format

### Endpoints
| Endpoint | Method | Body |
| --- | --- | --- |
| `/settings/account` | POST | email, password, two-factor |
| `/settings/display` | POST | theme, language, time zone, date format |

### History
1. The form was added in the first release.
2. Time zone was added later, at the bottom of the form.
3. Date format was added after that, also at the bottom.
4. Users reported that saving the theme also reset their password field.
5. This issue splits the form so that can't happen again.

### Testing
- Unit tests for each endpoint.
- A form test for each section's error display.
- A phone-width check in the browser.

### Rollout
1. Ship both sections behind the old *Save all* button.
2. Test on phones.
3. Remove *Save all*.
