## Translating

Translation catalogs and published languages are configured separately. Locales that are complete in every surface (Flask catalog and React copy) are listed in `REVIEWED_PUBLIC_LOCALES` in `config.py` and are published by the code (English is published since the visual review of 30 Nov 2026); `BABEL: HIDE_REVIEWED_LOCALES: true` in `config.yaml` hides them again. Keep
unfinished catalogs in `SUPPORTED_LOCALES`, but list only completed languages in
`PUBLIC_LOCALES`. Production should keep English hidden until its catalog has
been reviewed:

```yaml
BABEL:
  DEFAULT_LOCALE: "fi"
  SUPPORTED_LOCALES: ["fi", "en", "sv"]
  PUBLIC_LOCALES: ["fi"]
```

To preview unfinished translations locally, add the language temporarily to
`PUBLIC_LOCALES` in your local configuration. Do not publish that configuration
to production before the translation is complete.

### Extracting Strings to Translate

Use the repository script so both ordinary `_()` calls and the first argument
of `flash_message()` are extracted consistently:

```bash
./scripts/extract_translations.sh
```

`flash_message()` translates its message internally. Callers should therefore
pass a literal source message without wrapping it in `_()`. For messages with
runtime values, use named placeholders so the literal remains extractable and
translations can reorder the values:

```python
flash_message(
    "Toiminto epäonnistui: %(error)s",
    "error",
    error=str(error),
)
```

### Initializing Language Translation Files

> **Warning**: Only do this the first time when initializing language! This will remove all previous translations!

After extracting the strings, initialize translation files for the languages: you want to add. Use the following commands:

```bash
pybabel init -i messages.pot -d mielenosoitukset_fi/translations -l <wanted language code>
```

Replace `<wanted language code>` with the appropriate language codes, such as `fi` for Finnish, `en` for English, and `sv` for Swedish. For example:



### Updating Translation Files

If you add or change translatable strings in your code after the initial setup, you can update the translation files with the following command:

```bash
pybabel update -i messages.pot -d mielenosoitukset_fi/translations
```

This command will update the existing `.po` files with any new or modified strings from `messages.pot`.

### Translating the Strings

Open the `.po` files and add your translations. For example:

- **Finnish (fi):**
    ```po
    msgid "Hello, World!"
    msgstr "Hei, maailma!"
    ```

- **English (en):**
    ```po
    msgid "Hello, World!"
    msgstr "Hello, World!"
    ```

- **Swedish (sv):**
    ```po
    msgid "Hello, World!"
    msgstr "Hej, världen!"
    ```

### Compiling the `.mo` Files

After translating the `.po` files, compile them into `.mo` files:

```bash
python scripts/compile_translations.py
```

The `.mo` files are build output and are not tracked in git (they are listed in `.gitignore`), so only commit the `.po` files. CI, the production deploy and the Docker image (which previews use) run the same script. It generates the compiled `.mo` files for Flask-Babel to use in `translations/fi/LC_MESSAGES/messages.mo`, `translations/en/LC_MESSAGES/messages.mo`, and `translations/sv/LC_MESSAGES/messages.mo`.

### Email templates

Email templates in `mielenosoitukset_fi/templates/emails/` use Finnish source
text like the rest of the site. Wrap text in `{% trans trimmed %}…{% endtrans %}`
(with `{{ name }}` placeholders) or `{{ _("…") }}`, and render with an
environment from `mielenosoitukset_fi.emailer.environment.make_email_environment()`;
a bare `jinja2.Environment` cannot render translated templates. Pass
`locale="en"` (or `"sv"`) to `render_email`, `queue_email` or `send_now` to pick
the language. Without it, `queue_email` and `send_now` use the stored `language`
of a mail's only recipient (users setting), but only when that language is in
`PUBLIC_LOCALES`; everything else, including mail to several recipients, stays
Finnish. A subject is translated when the catalog has its Finnish text. Moderation mail (`admin_*.html`) is converted; the other
templates still need the same treatment.

### Machine translation of demonstrations

When no human translator has picked up an upcoming approved demonstration after
`DEMO_AUTO_TRANSLATE_GRACE_HOURS` (default 24), the `auto_translate_demos` job
translates it with Claude. The text is published with a visible machine
translation note and also queued as a pending proposal (`machine: true`) in
Käännöstyöjono. Approving or replacing the proposal removes the note. A
translation with links, addresses, numbers or tags that its source does not have,
or of a very different length, is only queued and is published when a human
approves it. It is on by default and needs
`ANTHROPIC_API_KEY` in the server config; set `DEMO_AUTO_TRANSLATE_ENABLED: false`
to stop it. It does nothing without the key. See `example.config.yaml` for the other settings
and `mielenosoitukset_fi/utils/demo_auto_translate.py` for the rules.
