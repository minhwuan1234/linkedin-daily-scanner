(() => {
  const firstTab = document.querySelector('#acceptanceFirstTab');
  const secondTab = document.querySelector('#acceptanceSecondTab');
  const firstPanel = document.querySelector('#acceptanceFirstPanel');
  const secondPanel = document.querySelector('#acceptanceSecondPanel');
  const list = document.querySelector('#acceptanceSecondList');
  const deleteButton = document.querySelector('#outreachAcceptanceDeleteSelectedButton');
  if (!firstTab || !secondTab || !firstPanel || !secondPanel || !list) return;
  const expandedJobs = new Set();
  let loadNumber = 0;

  function select(second) {
    firstTab.setAttribute('aria-selected', String(!second));
    secondTab.setAttribute('aria-selected', String(second));
    firstPanel.hidden = second;
    secondPanel.hidden = !second;
    if (deleteButton) deleteButton.hidden = second;
    if (second) load();
  }

  async function load() {
    const currentLoad = ++loadNumber;
    list.replaceChildren();
    list.textContent = 'Đang tải…';
    try {
      const jobs = getAcceptancePeriodRows(state.outreachRecentJobs || []);
      const results = await Promise.all(jobs.map(async job => {
        const response = await fetch(`/api/outreach/connect/jobs/${encodeURIComponent(job.id)}/second-attempts`);
        if (!response.ok) throw new Error('Không tải được danh sách');
        return { job, targets: (await response.json()).targets || [] };
      }));
      if (currentLoad !== loadNumber) return;
      list.replaceChildren();
      const tableHeader = document.createElement('div');
      tableHeader.className = 'acceptance-second-table-header';
      for (const label of ['Job', 'Connect', 'Profiles', 'Acceptance', 'Pending lần 1', 'Lần 2', 'Outcomes', 'Actions']) {
        const heading = document.createElement('span');
        heading.textContent = label;
        tableHeader.append(heading);
      }
      list.append(tableHeader);
      let count = 0;
      for (const { job, targets } of results) {
        if (!targets.length) continue;
        const group = document.createElement('section');
        group.className = 'acceptance-second-group';
        const heading = document.createElement('div');
        heading.className = 'acceptance-second-group-heading';
        const jobName = document.createElement('div');
        jobName.className = 'acceptance-second-job';
        const title = document.createElement('strong');
        title.textContent = getConnectCampaignLabel(job) || job.job_code || 'Batch';
        const created = document.createElement('span');
        created.className = 'outreach-table-subtext';
        created.textContent = formatDate(job.created_at);
        jobName.append(title, created);
        const connect = document.createElement('span');
        connect.className = `pill ${getOutreachPillClass(job.status)}`;
        connect.textContent = statusLabel(job.status);
        const acceptance = document.createElement('span');
        const acceptanceStatus = getAcceptanceDisplayStatus(job.acceptance);
        acceptance.className = `pill ${getOutreachPillClass(acceptanceStatus)}`;
        acceptance.textContent = getAcceptanceStatusLabel(job.acceptance);
        const queued = targets.filter(target => target.second_attempt_id).length;
        const accepted = targets.filter(target => target.second_acceptance_status === 'accepted').length;
        const failed = targets.filter(target => target.second_connect_status === 'failed').length;
        const outcomes = document.createElement('div');
        outcomes.className = 'acceptance-second-outcomes';
        outcomes.title = `Chưa xếp ${targets.length - queued} · Đã xếp ${queued - accepted - failed} · Accepted ${accepted} · Lỗi ${failed}`;
        outcomes.setAttribute('aria-label', outcomes.title);
        for (const [kind, total] of [
          ['accepted', accepted], ['queued', queued - accepted - failed],
          ['waiting', targets.length - queued], ['failed', failed],
        ]) {
          const segment = document.createElement('span');
          segment.className = `acceptance-second-outcome-${kind}`;
          segment.style.width = `${Math.max(0, total) / targets.length * 100}%`;
          outcomes.append(segment);
        }
        const toggle = document.createElement('button');
        toggle.type = 'button';
        toggle.className = 'secondary-button';
        toggle.textContent = expandedJobs.has(String(job.id)) ? 'Hide profiles' : 'View profiles';
        toggle.setAttribute('aria-expanded', String(expandedJobs.has(String(job.id))));
        for (const value of [jobName, connect, String(job.target_count || 0), acceptance, String(targets.length), `${queued} / ${targets.length}`, outcomes, toggle]) {
          const summaryCell = document.createElement('div');
          summaryCell.className = 'acceptance-second-summary-cell';
          if (value instanceof Node) summaryCell.append(value);
          else summaryCell.textContent = value;
          heading.append(summaryCell);
        }
        group.append(heading);
        const details = document.createElement('div');
        details.className = 'acceptance-second-details';
        details.hidden = !expandedJobs.has(String(job.id));
        toggle.addEventListener('click', () => {
          details.hidden = !details.hidden;
          const isOpen = !details.hidden;
          toggle.textContent = isOpen ? 'Hide profiles' : 'View profiles';
          toggle.setAttribute('aria-expanded', String(isOpen));
          if (isOpen) expandedJobs.add(String(job.id));
          else expandedJobs.delete(String(job.id));
        });
        for (const target of targets) {
          count++;
          const row = document.createElement('div');
          row.className = 'acceptance-second-row';
          const name = document.createElement('span');
          name.className = 'acceptance-second-profile';
          name.textContent = target.linkedin_url;
          const status = document.createElement('span');
          status.className = 'acceptance-second-state';
          status.textContent = target.second_attempt_id
            ? `Lần 2 · ${target.second_account_id} · ${target.second_acceptance_status !== 'not_checked' ? target.second_acceptance_status : target.second_connect_status}`
            : `Pending lần 1 · ${target.first_account_id}`;
          row.append(name, status);
          if (!target.second_attempt_id) {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'secondary-button';
            button.textContent = 'Connect lần 2';
            button.addEventListener('click', async () => {
              button.disabled = true;
              try {
                const response = await fetch(`/api/outreach/connect/targets/${encodeURIComponent(target.target_id)}/second-attempt`, { method: 'POST' });
                if (!response.ok) throw new Error((await response.json()).error || 'Không xếp được lượt 2');
                await load();
              } catch (error) {
                button.disabled = false;
                window.alert(error.message);
              }
            });
            row.append(button);
          }
          details.append(row);
        }
        group.append(details);
        list.append(group);
      }
      if (!count) list.replaceChildren('Không có người Pending trong kỳ đã chọn.');
    } catch (error) {
      if (currentLoad === loadNumber) list.textContent = error.message;
    }
  }

  firstTab.addEventListener('click', () => select(false));
  secondTab.addEventListener('click', () => select(true));
  document.querySelector('#outreachAcceptanceCampaignFilter')?.addEventListener('change', () => {
    if (secondTab.getAttribute('aria-selected') === 'true') setTimeout(load, 0);
  });
  document.querySelector('#outreachAcceptanceWeekMenu')?.addEventListener('click', () => {
    if (secondTab.getAttribute('aria-selected') === 'true') setTimeout(load, 0);
  });
})();
