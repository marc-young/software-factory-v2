STATUS: READY (round 3)

# Build: Rework the settings page

## Summary
- The settings form is two sections, each with its own save.
- Round 3 reports save errors next to the section.

## Changes
- `web/settings/form.py`: `AccountForm` and `DisplayForm` replace `SettingsForm`.
- `web/settings/views.py`: `save_account` and `save_display`.

## Acceptance criteria
1. [x] Account change saves only the account: `tests.test_settings.SettingsTest.test_account_only`
2. [x] Display change saves only the display: `tests.test_settings.SettingsTest.test_display_only`

## Validation
`python3 -m unittest discover` passed.

## Log
### Round 3
- Code review: the save handler swallowed errors. It returns the form with its errors now.
