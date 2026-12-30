/** City directory copy. Finnish is the source; English overrides it; Swedish inherits Finnish until translated. */
const fi = {
  title: 'Kaupungit',
  intro: 'Valitse kaupunki ja löydä tulevat mielenosoitukset. Tänään järjestettävät tapahtumat näet yhdellä painalluksella.',
  todayLink: 'Mielenosoitukset tänään',
  searchPanel: 'Etsi kaupunki', searchLabel: 'Etsi kaupunki', searchPlaceholder: 'Kirjoita kaupungin nimi', clearSearch: 'Tyhjennä haku',
  filterGroup: 'Näytettävät kaupungit', allCities: 'Kaikki kaupungit', todayEvents: 'Tänään tapahtumia',
  loading: 'Ladataan kaupunkeja…', failed: 'Kaupunkien lataaminen epäonnistui. Yritä uudelleen.', retry: 'Yritä uudelleen',
  count: (count: number) => `${count} ${count === 1 ? 'kaupunki' : 'kaupunkia'}`,
  activeTitle: 'Kaupungit, joissa on mielenosoituksia', otherTitle: 'Muut kaupungit',
  emptyToday: 'Ei tapahtumia tänään näissä kaupungeissa', emptyNone: 'Kaupunkia ei löytynyt',
  emptyHint: 'Kokeile toista hakua tai näytä kaikki kaupungit.', showAll: 'Näytä kaikki kaupungit',
  nav: 'Kaupungit',
  upcoming: (count: number) => count === 1 ? '1 tuleva mielenosoitus' : `${count} tulevaa mielenosoitusta`,
  today: (count: number) => `Tänään ${count} ${count === 1 ? 'mielenosoitus' : 'mielenosoitusta'}`,
};

const en: typeof fi = {
  title: 'Cities',
  intro: "Choose a city to find upcoming demonstrations. See today's events with one click.",
  todayLink: 'Demonstrations today',
  searchPanel: 'Find a city', searchLabel: 'Find a city', searchPlaceholder: 'Type a city name', clearSearch: 'Clear search',
  filterGroup: 'Cities to show', allCities: 'All cities', todayEvents: 'Events today',
  loading: 'Loading cities…', failed: 'Could not load cities. Please try again.', retry: 'Try again',
  count: (count: number) => `${count} ${count === 1 ? 'city' : 'cities'}`,
  activeTitle: 'Cities with demonstrations', otherTitle: 'Other cities',
  emptyToday: 'No events today in these cities', emptyNone: 'City not found',
  emptyHint: 'Try another search or show all cities.', showAll: 'Show all cities',
  nav: 'Cities',
  upcoming: (count: number) => count === 1 ? '1 upcoming demonstration' : `${count} upcoming demonstrations`,
  today: (count: number) => `${count} ${count === 1 ? 'demonstration' : 'demonstrations'} today`,
};

export const citiesCopy = (locale: string = 'fi') => locale === 'en' ? en : fi;
