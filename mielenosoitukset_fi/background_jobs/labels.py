"""Finnish names and descriptions for the admin job pages.

The job definitions keep their English text because it is stored in the job
documents and used by logs and tests. The admin pages show these labels
instead; a job without an entry here falls back to the stored text.
"""

LABELS = {
    "process_urgent_review_alerts": ("Kiireellisten tarkistusten hälytykset", "Täsmäyttää kiireellisten ilmoitusten Telegram-viestit, kun toiminto on erikseen otettu käyttöön."),
    "repeat_main": ("Toistuvien mielenosoitusten päivitys", "Käsittelee toistuvat mielenosoitukset ja luo niille lapsitapahtumat."),
    "update_main": ("Järjestäjätietojen päivitys", "Päivittää mielenosoitusten järjestäjätiedot."),
    "cl_main": ("Siivous ja linkitys", "Ajaa ylläpidon siivous- ja linkitysskriptin."),
    "prep": ("Analytiikan yhteenveto", "Laskee hallintapaneelien analytiikkaluvut."),
    "rebuild_d_analytics": ("Mielenosoitusten analytiikan uudelleenlaskenta", "Laskee mielenosoitusten katselulaskurit uudelleen raakatapahtumista ja korjaa liian suuret tai vanhentuneet luvut."),
    "run_preview": ("Esikatselukuvien päivitys", "Luo mielenosoituksille uudet esikatselukuvat."),
    "demo_sche": ("Mielenosoitusmuistutukset", "Lähettää muistutussähköpostit tilaajille."),
    "hide_past": ("Menneiden mielenosoitusten piilotus", "Arkistoi mielenosoitukset, jotka on jo pidetty."),
    "process_submit_notifications": ("Uusien ilmoitusten viestit", "Lähettää vahvistusviestin ilmoittajalle ja ilmoituksen ylläpidolle, kun mielenosoitus on lähetetty."),
    "process_ui_translation_sync": ("Käyttöliittymäkäännösten Git-vienti", "Vie hyväksytyt käyttöliittymäkäännökset Git-haaraan tai pull requestiin, kun vienti on otettu käyttöön."),
    "auto_close_cases": ("Tapausten automaattinen sulkeminen", "Sulkee tapaukset, joiden mielenosoitus, ehdotus tai organisaation muutos on jo käsitelty muualla. Tapausluettelo ei sulje tapauksia itse."),
    "process_support_tickets": ("Tukipyyntöjen vastaanotto (tuki@)", "Hakee tuki@-postilaatikon viestit, luo niistä tukipyyntötapaukset, lähettää automaattivastaukset ja välittää KIIREELLINEN-merkityt jatkoviestit."),
    "access_review_reminders": ("Ylläpito-oikeuksien tarkistus", "Pyytää ylläpitäjiä kertomaan, tarvitsevatko he yhä oikeuksiaan. Muistuttaa vastaamattomia, jos automaattiset viestit ovat käytössä."),
    "process_email_queue": ("Sähköpostijonon tyhjennys", "Lähettää jonoon jääneet viestit, vaikka niiden luonut prosessi olisi päättynyt."),
    "escalate_city_assignments": ("Kaupunkiylläpitäjän käsittelyn eskalointi (24 h)", "Siirtää kansalliselle tiimille mielenosoitukset, joita kaupunkiylläpitäjä ei ole käsitellyt vuorokaudessa."),
    "expire_undecided_demos": ("Päättämättömien menneiden mielenosoitusten sulkeminen", "Sulkee Vanhentunut-tilaan mielenosoitukset, joita kukaan ei hyväksynyt tai hylännyt ennen niiden päivää. Alle 14 päivää sitten menneiden ilmoittajille lähetetään anteeksipyyntöviesti, vanhemmat suljetaan hiljaa. EXPIRE_UNDECIDED_DEMOS=false kytkee pois."),
    "notify_overdue_moderation_reviews": ("Moderoinnin viivästysilmoitukset", "Lähettää ilmoittajalle yhden viestin, jos hylkäyksen tai poiston tarkistus on ollut auki yli viisi työpäivää. Hylkäys pysyy väliaikaisena, mitään ei päätetä automaattisesti."),
    "sync_org_admins": ("Organisaatioiden ylläpitäjäroolit", "Pitää tilien org_admin-roolit samana kuin omistaja- ja ylläpitäjäjäsenyydet, myös Go-rajapinnan tekemien muutosten jälkeen. Kytkentä pois: ORG_ADMIN_ROLE_ENABLED=0."),
    "deliver_case_notices": ("Ehdotustapaukset ja uusien tapausten ilmoitukset", "Avaa tapauksen jokaisesta avoimesta mielenosoitusehdotuksesta ja lähettää sivuston sisäisen ilmoituksen uusista tapauksista ylläpitäjille, jotka saavat nähdä ne. Ei tee mitään ilman kytkintä. Ei lähetä sähköpostia."),
    "deliver_admin_alerts": ("Bark-ilmoitukset hakemuksista ja myöhästyneistä tarkistuksista", "Lähettää Bark-ilmoituksen ylläpitäjille, jotka ovat tallentaneet oman avaimensa, kun kaupunkiadminhakemus saapuu tai moderoinnin tarkistus ylittää kahden tai viiden työpäivän rajan. Teksti ei sisällä henkilötietoja."),
    "purge_city_admin_applications": ("Kaupunkiadminhakemusten säilytysaika", "Poistaa ratkaistujen kaupunkiadminhakemusten vapaan tekstin säilytysajan jälkeen. Ei tee mitään ilman kytkintä CITY_ADMIN_APPLICATION_RETENTION_ENABLED."),
    "deliver_fundraising_reminder_confirmations": ("Keräysmuistutusten vahvistusviestit", "Jonottaa vahvistusviestin jokaiselle keräysmuistutuksen tilaukselle. Ei tee mitään ilman kytkintä FUNDRAISING_REMINDER_MAILS_ENABLED."),
    "send_fundraising_reminders": ("Keräyksen avautumismuistutus (kerran)", "Jonottaa yhden avautumismuistutuksen vahvistetuille tilaajille 16.11.2026 klo 00.00 Helsingin aikaa alkaen. Vaatii kytkimet FUNDRAISING_REMINDER_MAILS_ENABLED ja FUNDRAISING_REMINDER_BULK_SEND_APPROVED."),
    "purge_fundraising_reminders": ("Keräysmuistutusten säilytysaika", "Poistaa vahvistamattomat tilaukset kahden viikon kuluttua ja kaikki muistutustiedot 30 päivää keräyksen päättymisen (17.3.2027) jälkeen."),
    "purge_campaign_volunteers": ("Kampanjavapaaehtoisten säilytysaika", "Poistaa kaikki kampanjan vapaaehtoisilmoittautumiset, kun 31.5.2027 on ohitettu (1.6.2027 klo 00.00 Helsingin aikaa alkaen). Ei tee mitään ennen sitä."),
    "purge_suggestion_ips": ("Ehdotusten IP-osoitteiden säilytysaika", "Poistaa yli 90 päivää vanhoista organisaatio- ja mielenosoitusehdotuksista (ja niiden tapauksista) IP-osoitteen ja selaintiedot. Ei poista ehdotuksia. Ei tee mitään ilman kytkintä SUGGESTION_IP_PURGE_ENABLED."),
    "purge_personal_logs": ("Henkilötietolokien säilytysaika", "Säilyttää kirjautumis- ja väärinkäyttöilmoituslokit, mutta 12 kuukauden jälkeen typistää IP-osoitteen verkkoon ja poistaa selaintiedot ja ilmoittajan sähköpostin (ei käyttäjiltä, joilla on avoin turvallisuustapaus). Käsittelee samoin virheraportit, poistaa lomakkeiden tilannekuvat ilmoitusvirheistä 30 päivän ja koko virheen 90 päivän kuluttua sekä poistaa muistutustilausten IP-osoitteen ja selaintiedot 90 päivän kuluttua. Päällä oletuksena; PERSONAL_LOG_RETENTION_ENABLED=0 kytkee pois. Pseudonymisointi vaatii avaimen tiedostossa /etc/mielenosoitukset/pseudonym-pepper (tai PSEUDONYM_PEPPER), eikä tee mitään ilman sitä."),
    "purge_inactive_accounts": ("Käyttämättömien tilien poisto", "Varoittaa tavallisia tilejä, joilla ei ole ollut kirjautumista 24 kuukauteen, varoittaa uudelleen 23 päivän kuluttua ja poistaa tilin 30 päivän kuluttua, ellei käyttäjä kirjaudu. Ei koske ylläpitäjiä, org_admin-tilejä, lisäoikeuksia, organisaation omistajia tai ylläpitäjiä, tilejä joilla on avoin tapaus eikä tilejä ilman sähköpostia. Ei tee mitään ilman kytkintä INACTIVE_ACCOUNT_DELETION_ENABLED."),
    "purge_appeals": ("Valitusten säilytysaika", "Poistaa valittajan nimen, osoitteen, oman tekstin ja tilalinkin ratkaistuista tai peruutetuista valituksista 3 vuoden kuluttua päätöksestä (APPEAL_RETENTION_DAYS, oletus 1095). Säilyttää päätöksen ja tapauksen. Ei koske avoimia valituksia."),
    "purge_erased_accounts": ("Poistettujen tilien säilytysaika", "Poistaa henkilöllisyyssinetin ja säilytetyt muut kuin lokitiedot tileiltä, jotka on poistettu yli ERASURE_RETENTION_DAYS (oletus 730) päivää sitten."),
    "scrub_admin_log_secrets": ("Ylläpitolokin salaisuuksien poisto", "Kertaluontoinen työ: poistaa ennen 20.11.2026 kirjoitetuista ylläpidon pyyntölokeista tallennetut istuntoevästeet, pyyntöotsikot ja salasanatiivisteet. Rivit säilyvät. Ei tee mitään ensimmäisen onnistuneen ajon jälkeen."),
    "backfill_org_history": ("Organisaatiohistorian täydennys", "Kertaluontoinen työ: kopioi vanhat organisaatiotapahtumat ylläpitolokista (kuka, milloin, mitä; ennen ja jälkeen varmennettu) muutoshistoriaan vanhoiksi merkittyinä. Turvallinen toistaa, ei tee mitään ensimmäisen onnistuneen ajon jälkeen."),
    "touch_cancelled_demos": ("Peruttujen mielenosoitusten välimuistin päivitys", "Kertaluontoinen työ: asettaa updated_at-ajan mielenosoituksille, joiden peruutus, peruutuspyyntö tai palautus tallennettiin ilman sitä, jotta julkinen sivu näyttää oikean tilan. Jokainen muutos kirjataan auditointilokiin. Ei tee mitään ensimmäisen onnistuneen ajon jälkeen."),
    "deliver_pride_banner_confirmations": ("Pride-bannerin kantajien vahvistusviestit", "Jonottaa vahvistusviestin jokaiselle Pride-bannerin kantajan ilmoittautumiselle. Ei tee mitään ilman kytkintä PRIDE_BANNER_MAILS_ENABLED."),
    "purge_pride_banner_volunteers": ("Pride-bannerin kantajien säilytysaika", "Poistaa vahvistamattomat ilmoittautumiset kahden viikon kuluttua ja kaikki kantajatiedot 31.10.2027 alkaen, ellei myöhempää säilytyspäivää ole asetettu."),
    "deliver_opening_interest_confirmations": ("Kampanjan avautumiskiinnostuksen vahvistusviestit", "Jonottaa vahvistusviestin jokaiselle kampanjan avautumiskiinnostuksen ilmoittautumiselle. Ei tee mitään ilman kytkintä OPENING_INTEREST_MAILS_ENABLED."),
    "purge_opening_interest": ("Kampanjan avautumiskiinnostuksen säilytysaika", "Poistaa vahvistamattomat ilmoittautumiset kahden viikon kuluttua ja kaikki avautumiskiinnostuksen tiedot 13.3.2027 alkaen, ellei myöhempää säilytyspäivää ole asetettu."),
}


def localize(job):
    """Return ``job`` with Finnish ``name`` and ``description`` when known."""
    label = LABELS.get(job.get("key"))
    if not label:
        return job
    return {**job, "name": label[0], "description": label[1]}


def localize_run(run):
    """Return a stored run with the Finnish job name when its job key is known."""
    label = LABELS.get(run.get("job_key"))
    if not label:
        return run
    return {**run, "job_name": label[0]}
