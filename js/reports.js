/* Admin Reports view: choose a report and filters, preview it on screen, download it as CSV or PDF.
 * Talks to GET /api/reports/{kind} (see backend/app/routers/reports.py). Loaded by admin.html before admin.js,
 * which calls ReportsView.mount(main, services, feedback) when the Reports tab is open. */
(function () {
  'use strict';
  const KINDS = [
    ['statistics', 'Queue usage statistics', 'Users served, average and longest wait, and service rate.'],
    ['participation', 'User participation history', 'Every queue visit, with who, when, outcome and wait.'],
    ['users', 'Users and queue activity', 'One row per student with visit counts and average wait.'],
    ['services', 'Service details and queue activity', 'Service settings, queue status, and visit outcomes.']
  ];
  const OUTCOMES = ['Waiting', 'Served', 'Left queue', 'Removed'];
  const PREVIEW_ROWS = 200;
  const escape = value => String(value).replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  const cell = value => value === null || value === undefined || value === '' ? '–' : escape(value);
  // The viewer's own time zone (e.g. America/Chicago): report dates and times use it. Empty lets the server choose.
  function timeZone() {
    try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { return ''; }
  }

  function mount(main, services, feedback) {
    main.innerHTML = `<div class="page-heading"><div><h1>Reports</h1><p class="muted">Generate on-screen reports and download them as CSV or PDF. Dates and times are in your time zone${timeZone() ? ' (' + escape(timeZone()) + ')' : ''}.</p></div></div>
      <section class="panel report-panel"><form id="report-form" class="report-filters" novalidate>
        <div class="report-field wide"><label for="report-kind">Report</label><select id="report-kind">${KINDS.map(k => `<option value="${k[0]}">${escape(k[1])}</option>`).join('')}</select><small id="report-hint">${escape(KINDS[0][2])}</small></div>
        <div class="report-field"><label for="report-from">Joined from</label><input id="report-from" type="date"></div>
        <div class="report-field"><label for="report-to">Joined to</label><input id="report-to" type="date"></div>
        <div class="report-field"><label for="report-service">Service</label><select id="report-service"><option value="">All services</option>${services.map(s => `<option value="${s.id}">${escape(s.name)}</option>`).join('')}</select></div>
        <div class="report-field" id="report-outcome-field" hidden><label for="report-outcome">Outcome</label><select id="report-outcome"><option value="">Any outcome</option>${OUTCOMES.map(o => `<option>${o}</option>`).join('')}</select></div>
        <div class="report-actions"><button class="primary" type="submit" id="report-generate">Generate report</button><button type="button" id="report-csv">Download CSV</button><button type="button" id="report-pdf">Download PDF</button></div>
      </form></section>
      <section id="report-output" aria-live="polite"><div class="empty">Choose a report and select <strong>Generate report</strong>.</div></section>`;

    const $ = id => main.querySelector('#' + id);
    const kind = $('report-kind'), from = $('report-from'), to = $('report-to');
    const service = $('report-service'), outcome = $('report-outcome'), output = $('report-output');
    const buttons = ['report-generate', 'report-csv', 'report-pdf'].map($);

    // Filters as a query string, or null (after telling the user why) if they do not make sense.
    function query(extra) {
      from.setCustomValidity(''); to.setCustomValidity('');
      if (from.value && to.value && from.value > to.value) {
        to.setCustomValidity('The end date cannot be before the start date.'); to.reportValidity(); return null;
      }
      const params = new URLSearchParams();
      if (from.value) params.set('from', from.value);
      if (to.value) params.set('to', to.value);
      if (service.value) params.set('service_id', service.value);
      if (kind.value === 'participation' && outcome.value) params.set('outcome', outcome.value);
      const zone = timeZone();
      if (zone) params.set('tz', zone);
      Object.keys(extra || {}).forEach(key => params.set(key, extra[key]));
      const text = params.toString();
      return '/api/reports/' + encodeURIComponent(kind.value) + (text ? '?' + text : '');
    }

    async function busy(work) {
      buttons.forEach(b => { b.disabled = true; });
      try { await work(); } catch (error) { feedback((error && error.message) || 'Something went wrong.'); }
      finally { buttons.forEach(b => { b.disabled = false; }); }
    }

    function filterText(filters) {
      const parts = [];
      if (filters.from || filters.to) parts.push('Joined ' + (filters.from || 'the beginning') + ' to ' + (filters.to || 'today'));
      if (filters.service) parts.push('Service: ' + filters.service);
      if (filters.outcome) parts.push('Outcome: ' + filters.outcome);
      return parts.length ? parts.join(' · ') : 'No filters (all records)';
    }

    function show(report) {
      const shown = report.rows.slice(0, PREVIEW_ROWS);
      output.innerHTML = `<div class="report-stats">${report.summary.map(item => `<div class="stat"><span>${escape(item.label)}</span><strong>${cell(item.value)}</strong></div>`).join('')}</div>
        <section class="panel"><div class="panel-title"><div><h2>${escape(report.title)}</h2><p class="muted">${escape(filterText(report.filters))} · generated ${escape(report.generated_at)} ${escape(report.timezone || 'UTC')}</p></div><span class="muted">${report.rows.length} ${report.rows.length === 1 ? 'row' : 'rows'}</span></div>
        ${shown.length ? `<div class="table-scroll"><table><thead><tr>${report.columns.map(c => `<th scope="col">${escape(c.label)}</th>`).join('')}</tr></thead><tbody>${shown.map(row => `<tr>${report.columns.map(c => `<td>${cell(row[c.key])}</td>`).join('')}</tr>`).join('')}</tbody></table></div>` : '<div class="empty">No records match these filters.</div>'}
        ${report.rows.length > shown.length ? `<p class="muted report-note">Showing the first ${PREVIEW_ROWS} of ${report.rows.length} rows. Download the CSV or PDF for the full report.</p>` : ''}</section>`;
    }

    async function download(format) {
      const path = query({ format });
      if (!path) return;
      await busy(async () => {
        const file = await Api.download(path);
        const link = document.createElement('a');
        const url = URL.createObjectURL(file.blob);
        link.href = url;
        link.download = file.filename === 'download' ? 'queuesmart-' + kind.value + '.' + format : file.filename;
        document.body.appendChild(link); link.click(); link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        feedback(format.toUpperCase() + ' downloaded.');
      });
    }

    kind.addEventListener('change', () => {
      $('report-hint').textContent = KINDS.find(k => k[0] === kind.value)[2];
      $('report-outcome-field').hidden = kind.value !== 'participation';
    });
    $('report-form').addEventListener('submit', event => {
      event.preventDefault();
      const path = query();
      if (path) busy(async () => show(await Api.get(path)));
    });
    $('report-csv').addEventListener('click', () => download('csv'));
    $('report-pdf').addEventListener('click', () => download('pdf'));
  }

  window.ReportsView = { mount };
})();
