function toggleGridView() {
    const checkbox = document.getElementById('grid-view');

    const chartsContainer = document.getElementById('charts');
    const chartTitles = document.querySelectorAll('.chart-title');
    const barHeaders = document.querySelectorAll('.bar-head');
    const barLabels = document.querySelectorAll('.bar-label');
    const favoriteButtons = document.querySelectorAll('.favoriteStar');
    const bars = document.querySelectorAll('.bar');
    const voteTotalLabel = document.querySelectorAll('.vote-total-label');
    const legendColors = document.querySelectorAll('.legend-color');
    const legendLabels = document.querySelectorAll('.legend-text');
    const legendContainers = document.querySelectorAll('.judicial-retention-chart-legends');
    const finalResultsCheckmark = document.querySelectorAll('.checkmark');
    const checkboxSrLabel = document.querySelector('#gridViewSwitch .sr-only');

    let date = new Date();
    date.setTime(date.getTime() + (30 * 24 * 60 * 60 * 1000)); // 30 days
    let thirtyDayExpiration = date.toUTCString();

    if (checkbox.checked) {
        document.cookie = 'gridView=true; path=/; SameSite=strict; expires=' + thirtyDayExpiration;
        chartsContainer.classList.remove('column-view')
        chartsContainer.classList.add('grid-view');
        chartTitles.forEach(chartTitle => {
            chartTitle.classList.add('h5');
        });
        barHeaders.forEach(barHeader => {
            barHeader.classList.remove('px-lg-4');
            barHeader.classList.add('px-lg-3');
        });
        favoriteButtons.forEach(favoriteButton => {
            favoriteButton.classList.remove('favoriteButton')
            favoriteButton.classList.add('favoriteButton-grid')
        });
        barLabels.forEach(barLabel => {
            barLabel.style.fontSize = '20px';
        });
        finalResultsCheckmark.forEach(checkmark => {
            checkmark.style.fontSize = '20px';
            let currentX = parseFloat(checkmark.getAttribute('x')) || 0;
            checkmark.setAttribute('x', (currentX * 1.75).toString());
        });
        bars.forEach(bar => {
            bar.style.height = '25';
        });
        voteTotalLabel.forEach(voteTotalLabel => {
            voteTotalLabel.style.fontSize = '20px';
        });
        legendColors.forEach(legendColor => {
            legendColor.style.width = '15px';
            legendColor.style.height = '15px';
        });
        legendLabels.forEach(legendLabel => {
            legendLabel.style.fontSize = '12px';
        });
        legendContainers.forEach(legendContainer => {
            legendContainer.style.margin = '0.25em 0 0 0';
            legendContainer.style.paddingBottom = '0.25em';
        });
    } else {
        document.cookie = 'gridView=false; path=/; SameSite=strict; expires=' + thirtyDayExpiration;
        chartsContainer.classList.remove('grid-view');
        chartsContainer.classList.add('column-view');
        chartTitles.forEach(chartTitle => {
            chartTitle.classList.remove('h5');
        });
        barHeaders.forEach(barHeader => {
            barHeader.classList.remove('px-lg-3');
            barHeader.classList.add('px-lg-4');
        });
        favoriteButtons.forEach(favoriteButton => {
            favoriteButton.classList.remove('favoriteButton-grid')
            favoriteButton.classList.add('favoriteButton')
        });
        barLabels.forEach(barLabel => {
            barLabel.style.fontSize = '12px';
            barLabel.style.fontWeight = 'normal';
        });
        finalResultsCheckmark.forEach(checkmark => {
            checkmark.style.fontSize = '20px';
            let currentX = parseFloat(checkmark.getAttribute('x')) || 0;
            checkmark.setAttribute('x', (currentX / 1.75).toString());
        });
        bars.forEach(bar => {
            bar.style.height = '20';
        });
        voteTotalLabel.forEach(voteTotalLabel => {
            voteTotalLabel.style.fontSize = '12px';
        });
        legendColors.forEach(legendColor => {
            legendColor.style.width = '20px';
            legendColor.style.height = '20px';
        });
        legendLabels.forEach(legendLabel => {
            legendLabel.style.fontSize = '16px';
        });
        legendContainers.forEach(legendContainer => {
            legendContainer.style.margin = '0.5em 0 0 0';
            legendContainer.style.paddingBottom = '0.5em';
        });
    }
    checkboxSrLabel.textContent = checkbox.checked ? "On" : "Off";
}

window.onload = function() {
    const checkbox = document.getElementById('grid-view');

    if (checkbox) {
        if (document.cookie.split('; ').find(row => row.startsWith('gridView')).split('=')[1] === 'true') {
            checkbox.checked = true;
            toggleGridView();
        }
    }

    setTimeout(function() {
        document.documentElement.style.setProperty('--slider-before-transition', '.4s');
    }, 500);
};
