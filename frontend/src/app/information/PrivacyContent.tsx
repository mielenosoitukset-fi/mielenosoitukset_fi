import { useLocale } from '../locale';
import { PrivacyContentEn } from './en';
/** Published Finnish privacy notice. Keep wording and policy dates intact. */
export function PrivacyContent() {
  if (useLocale() === 'en') return <PrivacyContentEn />;
  return <>
    <section className="public-prose-card">
      <h2>Lyhyesti</h2>
      <ul>
        <li>Keräämme vain tiedot, joita palvelun toimintaan tarvitaan.</li>
        <li>Emme myy tietoja emmekä käytä niitä mainontaan.</li>
        <li>Analytiikkaevästeet ovat päällä vain, jos hyväksyt ne.</li>
        <li>Voit pyytää tietojesi näyttämistä, korjaamista tai poistamista osoitteesta <a href="mailto:tuki@mielenosoitukset.fi">tuki@mielenosoitukset.fi</a>.</li>
      </ul>
    </section>

    <section className="public-prose-card">
      <h2>Rekisterinpitäjä ja yhteystiedot</h2>
      <p>Rekisterinpitäjä on riippumattomana ja voittoa tavoittelemattomana projektina ylläpidettävä Mielenosoitukset.fi-palvelu.</p>
      <p>
        Tietosuojakysymykset ja pyynnöt oikeuksiesi käyttämiseksi:{' '}
        <a href="mailto:tuki@mielenosoitukset.fi">tuki@mielenosoitukset.fi</a>
      </p>
    </section>

    <section className="public-prose-card">
      <h2>Mitä tietoja käsittelemme ja millä perusteella</h2>
      <p>Tiedot saadaan pääasiassa sinulta itseltäsi sekä käyttämästäsi selaimesta ja laitteesta palvelun käytön aikana.</p>
      <ul>
        <li>
          <strong>Käyttäjätili:</strong> käyttäjänimi, sähköpostiosoite, salasanan tiiviste, näyttönimi, profiili, käyttöoikeudet ja asetukset.
          Peruste: sopimus, eli pyytämäsi palvelun ja käyttöehtojen toteuttaminen (tietosuoja-asetuksen 6 artiklan 1 kohdan b alakohta).
        </li>
        <li>
          <strong>Mielenosoituksen ilmoittaminen:</strong> ilmoittajan ja järjestäjän nimi, sähköpostiosoite, verkkosivut ja organisaatiotiedot. Julkisesti näytetään vain ne yhteystiedot, jotka valitset näkyviin.
          Peruste: pyytämäsi palvelun toteuttaminen.
        </li>
        <li>
          <strong>Kaupunkiadmin- ja organisaatiotilihakemukset:</strong> hakemuksen tekstit, paikkakunnat, organisaation tiedot, hakijan yhteystiedot ja rooli, hakemuksen tila ja käsittelyhistoria. Hakemukset näkevät ylläpitäjät ja kaupunkiadmin-hakemuksissa myös haettujen paikkakuntien kaupunkiadminit.
          Peruste: pyytämäsi palvelun toteuttaminen ja oikeutettu etu varmistaa, että oikeuksia saavat vain oikeat edustajat (f alakohta).
        </li>
        <li>
          <strong>Muistutukset, yhteydenotot, ehdotukset ja raportit:</strong> sähköpostiosoite ja viestin sisältö.
          Peruste: pyyntösi hoitaminen. Mielenosoituksen muistutuksessa lisäksi IP-osoite ja selaimen User-Agent-tieto väärinkäytösten estämiseksi (oikeutettu etu).
        </li>
        <li>
          <strong>Kampanjan ilmoittautumiset (pienkeräyksen muistutus, avajaiset, vapaaehtoiset ja Pride-banderollin kantajat):</strong> sähköpostiosoite, nimi tai nimimerkki, vapaaehtoisesti paikkakunta ja vapaa lisätieto sekä lomakkeen kysymysten vastaukset. Lisäksi tallennamme suostumuksen ajankohdan ja tekstin version sekä sen, onko osoite vahvistettu. Puhelinnumeroa ja kotiosoitetta ei kysytä. Aiemmin ilmoittautuneilta vapaaehtoisilta on voitu kysyä myös puhelinnumero.
          Peruste: suostumuksesi (a alakohta). Käytämme tietoja vain siihen yhteydenpitoon, johon ilmoittauduit. Voit perua ilmoittautumisen milloin tahansa viestin linkistä, jolloin tiedot poistetaan heti. IP-osoitetta ei tallenneta ilmoittautumisen yhteyteen. Väärinkäytösten estämiseksi ilmoittautumisyritysten määrää rajoitetaan tiivistetyllä tunnisteella, josta ei voi päätellä IP-osoitetta.
        </li>
        <li>
          <strong>Mielenosoitusten seuranta sähköpostilla (kaupungit ja aihetunnisteet):</strong> sähköpostiosoite,
          seurattavat kaupungit ja aihetunnisteet, viestien tiheys (viikoittain tai heti), suostumuksen ajankohta ja
          tekstin versio, vahvistuksen ajankohta sekä lista jo lähetetyistä mielenosoituksista, jotta samaa ei
          lähetetä kahdesti. Lisäksi tallennamme tilauksen tapahtumat (tilaus, vahvistus, lähetetty yhteenveto)
          aikaleimoineen ilman henkilötietoja. IP-osoitetta ja User-Agent-tietoa ei tallenneta. Peruste: suostumuksesi
          (a alakohta). Voit lopettaa tilauksen milloin tahansa viestin linkistä, jolloin tiedot poistetaan heti.
        </li>
        <li>
          <strong>Tietoturva ja lokit:</strong> IP-osoite, User-Agent-tieto, aikaleima, pyydetty osoite, kirjautumisen tai toiminnon onnistuminen sekä virheen tai väärinkäytön syy. Ylläpitäjien toimista ja tietokantamuutoksista tallennetaan muutoshistoria.
          Peruste: oikeutettu etu suojata palvelua, käyttäjiä ja tietoja sekä selvittää häiriöitä ja väärinkäytöksiä (f alakohta).
        </li>
        <li>
          <strong>Ylläpidon ilmoitussähköpostit:</strong> ylläpitäjille ja tapausten käsittelijöille lähtevissä ilmoitussähköposteissa on seurantakuva, josta näemme, milloin viesti on avattu. Siitä ei tallenneta IP-osoitetta, selaintietoja eikä sähköpostiosoitetta. Käyttäjille lähteviä sähköposteja ei seurata.
        </li>
        <li>
          <strong>Katseluanalytiikka:</strong> omat koontitilastomme siitä, mitä sivuja katsotaan. Kävijää ei tallenneta IP-osoitteella, evästeellä tai profiilina, vaan viikoittain vaihtuvalla tiivisteellä, josta henkilöä ei voi tunnistaa.
          Peruste: oikeutettu etu ymmärtää ja parantaa palvelua.
        </li>
        <li>
          <strong>Matomo-analytiikka:</strong> sivunäytöt ja laitteen perustiedot evästeiden avulla, vain jos hyväksyt analytiikkaevästeet.
          Peruste: suostumuksesi.
        </li>
      </ul>
      <p>Lisäksi voimme käsitellä tietoja lakisääteisen velvoitteen täyttämiseksi tai oikeusvaateen laatimiseksi, esittämiseksi tai puolustamiseksi (c ja f alakohta).</p>
    </section>

    <section className="public-prose-card">
      <h2>Julkiset tiedot</h2>
      <p>Mielenosoitusten tiedot on tarkoitettu julkaistaviksi. Järjestäjän nimi tai yhteystieto näytetään vain ilmoituksessa tekemiesi valintojen mukaan. Julkisia tietoja voivat lukea myös hakukoneet ja muut palvelut.</p>
    </section>

    <section className="public-prose-card">
      <h2>Evästeet</h2>
      <ul>
        <li><strong>Välttämättömät:</strong> kirjautumisen, tietoturvan ja palvelun toiminnan evästeet sekä selaimeen tallennetut käyttöliittymävalinnat ja tykkäykset. Ne eivät vaadi suostumusta.</li>
        <li><strong>Analytiikka:</strong> Matomo lataa evästeensä vasta, kun hyväksyt ne sivun alareunan ilmoituksesta. Hylkääminen on yhtä helppoa kuin hyväksyminen. Valintasi tallennetaan 180 päiväksi evästeeseen moso_consent.</li>
      </ul>
      <p>
        <button type="button" className="btn btn-secondary" onClick={() => (window as Window & { mosoConsent?: { open: () => void } }).mosoConsent?.open()}>
          Muuta evästevalintaa
        </button>
      </p>
      <p>Voit myös poistaa tai estää evästeet selaimen asetuksista. Välttämättömien evästeiden estäminen voi rikkoa kirjautumisen ja muita toimintoja.</p>
    </section>

    <section className="public-prose-card">
      <h2>Kenelle tietoja annetaan</h2>
      <p>Tietoja käsittelevät vain ylläpitäjät ja palveluntarjoajat, joita tarvitaan palvelun ajamiseen, sähköpostien lähettämiseen, varmuuskopiointiin ja tietoturvaan. Palveluntarjoajat käsittelevät tietoja meidän ohjeidemme mukaan. Tietoja voidaan luovuttaa viranomaiselle lain tai sitovan pyynnön perusteella. Tietoja ei myydä.</p>
      <p>Jos palveluntarjoaja käsittelee tietoja Euroopan talousalueen ulkopuolella, käytämme tietosuoja-asetuksen vaatimaa siirtoperustetta ja suojatoimia.</p>
    </section>

    <section className="public-prose-card">
      <h2>Kuinka kauan tietoja säilytetään</h2>
      <ul>
        <li><strong>Käyttäjätili ja palvelupyynnöt:</strong> niin kauan kuin tili tai pyyntö on voimassa. Avoimen tapauksen tiedot säilytetään, kunnes tapaus on suljettu. Mielenosoitusten julkaisu- ja muutoshistoria voidaan säilyttää tapahtuman jälkeenkin palvelun historian, moderoinnin ja oikeusvaateiden vuoksi.</li>
        <li><strong>Kirjautumislokit, väärinkäytösilmoitukset ja virheilmoitukset (tietoturvalokit):</strong> säilytetään toistaiseksi tietoturvan ja väärinkäytön selvittämiseksi. 12 kuukauden jälkeen IP-osoite typistetään verkon tasolle ja korvataan pseudonyymillä (avaimellinen tiiviste), ja sähköpostiosoite korvataan samoin. Samasta IP-osoitteesta tai sähköpostista tehdyt rivit voidaan siten yhdistää esimerkiksi toistuvan häirinnän selvittämiseksi, mutta alkuperäistä arvoa ei voi lukea ilman erillistä avainta, jota ei säilytetä tietokannassa. User-Agent poistetaan. Jos käyttäjää koskee avoin turvallisuustapaus, tietoja ei pseudonymisoida ennen tapauksen päättymistä.</li>
        <li><strong>Lomakkeen lähetysvirheet:</strong> lomaketiedot 30 päivää. 90 päivän jälkeen IP-osoite typistetään ja pseudonymisoidaan ja User-Agent poistetaan.</li>
        <li><strong>Mielenosoituksen muistutuksen IP-osoite ja User-Agent:</strong> 90 päivän jälkeen IP-osoite typistetään ja pseudonymisoidaan ja User-Agent poistetaan. Sähköpostiosoite säilyy, kunnes perut muistutuksen.</li>
        <li><strong>Salasanan palautuslinkin käyntitiedot:</strong> 30 päivän jälkeen IP-osoite ja sähköpostiosoite pseudonymisoidaan, User-Agent ja linkin tiiviste poistetaan.</li>
        <li><strong>Ylläpidon sähköpostien avaustieto:</strong> 90 päivää.</li>
        <li><strong>Ylläpidon toimien ja tietokantamuutosten historia:</strong> 2 vuotta.</li>
        <li><strong>Kaupunkiadmin-hakemus:</strong> kunnes se on käsitelty. Hylätyn tai perutun hakemuksen tekstit poistetaan 90 päivän ja hyväksytyn 365 päivän kuluttua päätöksestä. Paikkakunnat, tila ja päivämäärät jäävät.</li>
        <li><strong>Organisaatiotilihakemus:</strong> vahvistamaton hakemus poistetaan viikon kuluttua.</li>
        <li><strong>Muutoksenhaku ja valitus:</strong> valittajan tiedot poistetaan 3 vuoden kuluttua päätöksestä. Avointa valitusta ei poisteta.</li>
        <li><strong>Pienkeräyksen muistutus:</strong> viimeistään 17.3.2027. Jo lähetetystä muistutuksesta jää vain osoitteen tiiviste samaan päivään asti, jotta viestiä ei lähetetä kahdesti.</li>
        <li><strong>Kampanjan avajaiset:</strong> 13.3.2027.</li>
        <li><strong>Kampanjan vapaaehtoiset:</strong> 31.5.2027 jälkeen.</li>
        <li><strong>Pride-banderollin kantajat:</strong> 31.10.2027 mennessä.</li>
        <li><strong>Mielenosoitusten seuranta:</strong> kunnes lopetat tilauksen, mutta enintään 24 kuukautta viimeisestä vahvistuksesta. Vahvistamaton tilaus poistetaan kahden viikon kuluttua.</li>
        <li><strong>Vahvistamattomat ilmoittautumiset:</strong> vapaaehtoiset ja Pride-banderollin kantajat poistetaan viikon, muistutus ja avajaiset kahden viikon kuluttua.</li>
        <li><strong>Varmuuskopiot:</strong> poistetut tiedot häviävät varmuuskopioista kierron mukana, viimeistään 90 päivässä.</li>
      </ul>
      <p>Joillekin muille lokeille ei ole vielä automaattista poistoa. Niiden säilytysaikoja tarkennetaan. Tietoja voidaan säilyttää pidempään, jos laki edellyttää tai oikeusvaateen vuoksi. Tarpeettomat tiedot poistetaan tai anonymisoidaan.</p>
    </section>

    <section className="public-prose-card">
      <h2>Tilin poistaminen</h2>
      <p><strong>Käyttämättömät tilit.</strong> Jos tavallisella tilillä ei ole kirjauduttu 24 kuukauteen, lähetämme siitä sähköpostia ja poistamme tilin 30 päivän kuluttua, ellet kirjaudu sisään. Muistutamme vielä 7 päivää ennen poistoa. Kirjautuminen peruu poiston. Poisto ei koske ylläpitäjiä, organisaatioiden omistajia ja ylläpitäjiä, tilejä joilla on laajemmat oikeudet eikä tilejä, joilla on avoin tapaus.</p>
      <p>Kun tili poistetaan, poistamme kirjautumistiedot, asetukset ja muut vain tiliä varten tallennetut tiedot sekä tavalliset henkilötiedot.</p>
      <p>Väärinkäytösten selvittämiseen tarvittavat tiedot säilytetään: kirjautumis- ja hallintalokit, väärinkäytösilmoitukset ja moderointitapaukset. Niistä korvataan nimi, käyttäjätunnus, sähköpostiosoite ja tilin tunnus peitenimellä (poistettu-…), josta henkilöä ei voi suoraan tunnistaa. IP-osoitteet säilyvät. Ylläpitäjien ja muiden laajemmilla oikeuksilla toimineiden tilien tiedot säilytetään samalla tavalla, jotta ylläpidon toimet voidaan selvittää jälkikäteen.</p>
      <p>Alkuperäiset tunnistetiedot tallennetaan salattuina. Salauksen voi purkaa vain palvelun ulkopuolella säilytettävällä avaimella ja vain väärinkäytöksen selvittämiseksi tai lakisääteisen velvoitteen vuoksi. Salatut tunnistetiedot ja muut säilytetyt henkilötiedot poistetaan kahden vuoden kuluttua tilin poistamisesta. Sen jälkeen jäljelle jäävät kirjaukset eivät ole yhdistettävissä henkilöön. Peruste: oikeutettu etu (f alakohta).</p>
    </section>

    <section className="public-prose-card">
      <h2>Tietojen suojaaminen</h2>
      <p>Käytämme salattuja yhteyksiä, salasanojen tiivistämistä, käyttöoikeuksien rajausta sekä turvallisuus- ja muutoslokeja. Täydellistä tietoturvaa ei voi taata. Tietoturvaloukkauksesta ilmoitamme viranomaiselle ja tarvittaessa sinulle lain edellyttämällä tavalla.</p>
    </section>

    <section className="public-prose-card">
      <h2>Sinun oikeutesi</h2>
      <p>Sinulla on oikeus:</p>
      <ul>
        <li>saada tieto siitä, mitä tietoja sinusta käsitellään, ja saada niistä kopio;</li>
        <li>pyytää virheellisten tietojen oikaisua;</li>
        <li>pyytää tietojen poistamista tai käsittelyn rajoittamista;</li>
        <li>vastustaa oikeutettuun etuun perustuvaa käsittelyä;</li>
        <li>peruuttaa suostumus milloin tahansa. Peruutus ei vaikuta aiemman käsittelyn lainmukaisuuteen;</li>
        <li>saada itse antamasi tiedot koneluettavassa muodossa, kun siirto-oikeus soveltuu.</li>
      </ul>
      <p>Oikeudet eivät ole ehdottomia: esimerkiksi lakisääteinen velvoite tai oikeusvaateen puolustaminen voi estää poiston. Voimme pyytää lisätietoja henkilöllisyytesi varmistamiseksi. Vastaamme ilman aiheetonta viivytystä ja viimeistään kuukauden kuluessa.</p>
      <p>Pyynnöt: <a href="mailto:tuki@mielenosoitukset.fi">tuki@mielenosoitukset.fi</a>.</p>
    </section>

    <section className="public-prose-card">
      <h2>Valitus valvontaviranomaiselle</h2>
      <p>Jos katsot, että käsittelemme tietojasi lainvastaisesti, voit tehdä valituksen tietosuojavaltuutetun toimistolle. Yhteystiedot: <a href="https://tietosuoja.fi/" rel="noopener noreferrer">tietosuoja.fi</a>.</p>
    </section>
  </>;
}
