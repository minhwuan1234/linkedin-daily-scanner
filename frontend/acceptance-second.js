(() => {
  const firstTab = document.querySelector('#acceptanceFirstTab');
  const secondTab = document.querySelector('#acceptanceSecondTab');
  const firstPanel = document.querySelector('#acceptanceFirstPanel');
  const secondPanel = document.querySelector('#acceptanceSecondPanel');
  const list = document.querySelector('#acceptanceSecondList');
  const deleteButton = document.querySelector('#outreachAcceptanceDeleteSelectedButton');
  if (!firstTab || !secondTab || !firstPanel || !secondPanel || !list) return;

  function select(second) {
    firstTab.setAttribute('aria-selected', String(!second));
    secondTab.setAttribute('aria-selected', String(second));
    firstPanel.hidden = second;
    secondPanel.hidden = !second;
    if (deleteButton) deleteButton.hidden = second;
    if (second) load();
  }

  async function load() {
    list.replaceChildren();
    list.textContent = 'Đang tải…';
    try {
      const jobs = getAcceptancePeriodRows(state.outreachRecentJobs || []);
      const results = await Promise.all(jobs.map(async job => {
        const response = await fetch(`/api/outreach/connect/jobs/${encodeURIComponent(job.id)}/second-attempts`);
        if (!response.ok) throw new Error('Không tải được danh sách');
        return { job, targets: (await response.json()).targets || [] };
      }));
      list.replaceChildren();
      let count = 0;
      for (const { job, targets } of results) {
        if (!targets.length) continue;
        const group = document.createElement('section');
        group.className = 'acceptance-second-group';
        const heading = document.createElement('div');
        heading.className = 'acceptance-second-group-heading';
        const title = document.createElement('strong');
        title.textContent = job.display_name || job.batch_name || job.job_code || 'Batch';
        const total = document.createElement('small');
        total.textContent = `${targets.length} profiles`;
        heading.append(title, total);
        group.append(heading);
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
          group.append(row);
        }
        list.append(group);
      }
      if (!count) list.textContent = 'Không có người Pending trong kỳ đã chọn.';
    } catch (error) {
      list.textContent = error.message;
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
