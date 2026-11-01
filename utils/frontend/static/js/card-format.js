/*
 * Job-card text formatters, shared by the app (templates/index.html) and the Job Card Lab
 * (templates/labs/sample.html). Plain script, no build step: it sets window.MagCardFormat, and
 * also exports it for node so tests/frontend/test_card_format.py can run it against real board
 * strings. See docs/plans/job-card-lab.md.
 */
(function (root) {
'use strict';
const NO_PAY = 'Not Specified';
// Location: "City, ST" (US country dropped, state names abbreviated, middle parts like a
// metro area dropped); non-US keeps its country. The listed string stays in the hover tip.
const STATES = {alabama:'AL',alaska:'AK',arizona:'AZ',arkansas:'AR',california:'CA',colorado:'CO',connecticut:'CT',delaware:'DE','district of columbia':'DC',florida:'FL',georgia:'GA',hawaii:'HI',idaho:'ID',illinois:'IL',indiana:'IN',iowa:'IA',kansas:'KS',kentucky:'KY',louisiana:'LA',maine:'ME',maryland:'MD',massachusetts:'MA',michigan:'MI',minnesota:'MN',mississippi:'MS',missouri:'MO',montana:'MT',nebraska:'NE',nevada:'NV','new hampshire':'NH','new jersey':'NJ','new mexico':'NM','new york':'NY','north carolina':'NC','north dakota':'ND',ohio:'OH',oklahoma:'OK',oregon:'OR',pennsylvania:'PA','rhode island':'RI','south carolina':'SC','south dakota':'SD',tennessee:'TN',texas:'TX',utah:'UT',vermont:'VT',virginia:'VA',washington:'WA','west virginia':'WV',wisconsin:'WI',wyoming:'WY'};
const STATE_CODES = new Set(Object.values(STATES));
const IS_US = /^(us|usa|u\.s\.a?\.?|united states( of america)?)$/i;
const stateOf = p => STATE_CODES.has(p.toUpperCase()) && p.length === 2 ? p.toUpperCase() : STATES[p.toLowerCase()] || '';
function fmtLocation(raw, mode){
  const s = (raw || '').trim();
  if (!s || mode === 'full') return s;
  const parts = s.split(/\s*,\s*/).filter(Boolean);
  if (/^remote\b/i.test(parts[0])) return 'Remote';
  let country = '';
  if (IS_US.test(parts[parts.length - 1])) parts.pop();
  else if (parts.length > 1 && !stateOf(parts[parts.length - 1])) country = parts.pop();
  if (!parts.length) return country || 'United States';
  const city = parts[0];
  if (mode === 'city' || parts.length === 1) return city + (country && mode !== 'city' ? ', ' + country : '');
  const st = parts.slice(1).reverse().map(stateOf).find(Boolean);
  return city + (st ? ', ' + st : '') + (country ? ', ' + country : '');
}
// Pay: one currency symbol, thousands as k, one period suffix ("$145k–210k/yr", "$20–40/hr").
// Bonus/equity/OTE text is dropped from the chip and flagged with "+"; the listed string stays
// in the hover tip. Anything without a number is returned untouched.
const CURRENCY = {USD:'$',CAD:'C$',AUD:'A$',GBP:'£',EUR:'€',INR:'₹',JPY:'¥'};
function fmtPay(raw, mode){
  if (mode === 'full' || raw === NO_PAY) return {text:raw, extra:false};
  // The first listed figure wins: cut at "+ bonus", "plus", ";", " / " or ", " (zones, levels, cities).
  const main = raw.split(/\s\+\s|\s+plus\s+|;|\s\/\s|,\s/i)[0];
  const nums = [...main.matchAll(/(\d[\d,]*(?:\.\d+)?)(\s*[kK]\b)?(\s*%)?/g)].filter(m => !m[3])
    .map(m => parseFloat(m[1].replace(/,/g, '')) * (m[2] ? 1000 : 1)).filter(n => n > 0);
  if (!nums.length) return {text:raw, extra:false};
  const code = (raw.match(/\b(USD|CAD|AUD|GBP|EUR|INR|JPY)(?![A-Za-z])/) || [])[1];
  const cur = code ? CURRENCY[code] : ((raw.match(/[$£€₹¥]/) || [])[0] || '$');
  const lo = nums[0], hi = nums.length > 1 && nums[1] > lo ? nums[1] : lo;
  const period = t => /hour|hourly|\/\s*hr\b|\bhr\b/i.test(t) ? '/hr' : /year|yearly|annual|\/\s*yr\b|\byr\b/i.test(t) ? '/yr'
    : /month/i.test(t) ? '/mo' : /week/i.test(t) ? '/wk' : /\bday\b|daily/i.test(t) ? '/day' : '';
  // A one-off amount ("$15k relocation bonus") gets no period rather than a guessed one.
  const per = period(main) || (/bonus|stipend|relocation/i.test(main) ? '' : period(raw) || (hi >= 1000 ? '/yr' : '/hr'));
  const f = n => n >= 1000 ? (n / 1000 >= 10 ? Math.round(n / 1000) : +(n / 1000).toFixed(1)) + 'k' : String(+n.toFixed(2));
  return {text:cur + f(lo) + (hi !== lo ? '–' + f(hi) : '') + per, extra:/bonus|equity|commission|\bote\b|stock|rsu|sign-?on/i.test(raw)};
}

root.MagCardFormat = {fmtLocation, fmtPay, NO_PAY};
if (typeof module !== 'undefined' && module.exports) module.exports = root.MagCardFormat;
})(typeof window !== 'undefined' ? window : globalThis);
