let date = new Date();
date.setTime(date.getTime() + (30 * 24 * 60 * 60 * 1000)); // 30 days
let thirtyDayExpiration = "; expires=" + date.toUTCString();
let cookieStringValues = getCookieValue('currentUserFavoriteCharts');
let favoriteChartsArray = setFavoriteChartsArray(cookieStringValues);
let favoriteButtons = document.querySelectorAll('.favoriteButton');
let gridViewSwitch = document.getElementById('gridViewSwitch');
const chartsContainer = document.getElementById('charts');

favoriteButtons.forEach(function (button) {
    button.addEventListener('click', function () {
        updateFavoriteChartsArray(this.dataset.office);
    });
});

favoriteButtons.forEach(function (button) {
    button.addEventListener('keydown', function (event) {
        // "Enter" (key code 13)
        if (event.key === 'Enter' || event.keyCode === 13) {
            updateFavoriteChartsArray(this.dataset.office);
        }
    });
});

function updateFavoriteChartsArray(office) {
    let chartID = officeNameToChartID(office);
    let favoriteButtonID = officeNameToFavoriteButtonID(office);
    if (favoriteChartsArray.length === 0) {
        addOfficeToCookie(office);
        addActiveClassToFavoriteButton(favoriteButtonID);
    } else {
        if (!favoriteChartsArray.includes(office)) {
            addOfficeToCookie(office);
            addActiveClassToFavoriteButton(favoriteButtonID);
        } else {
            let userResponse = confirm("Are you sure you want to unfollow this race? This action will " +
                "remove the race from your Following page.");
            if (userResponse) {
                removeOfficeFromCookie(office);
                removeActiveClassFromFavoriteButton(favoriteButtonID);
                removeChartFromFollowingPage(chartID);
                if (window.location.pathname === '/following') {
                    if (favoriteChartsArray.length < 2) {
                        if (gridViewSwitch) {
                            gridViewSwitch.remove()
                        }
                        chartsContainer.classList.remove('grid-view');
                        chartsContainer.classList.add('column-view');
                    }
                }
            }
        }
    }
}

function getCookieValue(name) {
    // this will return -1 if the cookie doesn't exist
    let cookieExists = document.cookie.indexOf(name);
    if (cookieExists === -1) {
        return '';
    } else {
        return document.cookie
            .split("; ")
            .find((row) => row.startsWith(name))
            ?.split("=")[1];
    }
}

function setFavoriteChartsArray(cookieStringValues) {
    return cookieStringValues === '' ? [] : convertStringToArray(cookieStringValues, ",");
}

function convertStringToArray(cookieStringValues, delimiter) {
    return cookieStringValues.split(delimiter);
}

function addOfficeToCookie(office){
    favoriteChartsArray.push(office);
    document.cookie = 'currentUserFavoriteCharts=' + favoriteChartsArray.toString() + thirtyDayExpiration + "; path=/;SameSite=Strict";
}

function removeOfficeFromCookie(office){
    let index = favoriteChartsArray.indexOf(office);
    favoriteChartsArray.splice(index, 1);
    document.cookie = 'currentUserFavoriteCharts=' + favoriteChartsArray.toString() + thirtyDayExpiration + "; path=/;SameSite=Strict";
}

function officeNameToFavoriteButtonID(office) {
    return office.replace(/[^\w\s-]/g, '').replace(/\s+/g, '_');
}

function officeNameToChartID(office) {
    return office.replace(/[^\w\s-]/g, '').replace(/\s+/g, '_');
}

function addActiveClassToFavoriteButton(favoriteButtonID){
    let currentChart = document.getElementById(favoriteButtonID);
    currentChart.classList.add("active");
}

function removeActiveClassFromFavoriteButton(favoriteButtonID){
    let currentChart = document.getElementById(favoriteButtonID);
    currentChart.classList.remove("active");
}

function removeChartFromFollowingPage(chartID){
    if (checkPageRoute() === "following") {
        let chart = d3.select("#chart-"+chartID)
        chart.remove();
        if(isCookieEmpty("currentUserFavoriteCharts")) {
            let emptyResultsDiv = createEmptyResultsDiv();
            let sealOfTheStateOfTennesseeImg = createSealOfTheStateOfTennesseeImg();
            let emptyResultsText = createEmptyResultsText();
            emptyResultsDiv.appendChild(sealOfTheStateOfTennesseeImg);
            emptyResultsDiv.appendChild(emptyResultsText);
            let containerDiv = document.getElementById("charts");
            containerDiv.appendChild(emptyResultsDiv);
        }
    }
}

function checkPageRoute(){
    let currentPath = window.location.pathname;
    let currentPathArray = currentPath.split('/');
    return currentPathArray[currentPathArray.length - 1];
}

function isCookieEmpty(cookieName){
    let cookies = document.cookie.split(';');
    for (let i = 0; i < cookies.length; i++) {
        let cookie = cookies[i].trim();
        if (cookie.startsWith(cookieName + '=')) {
            let value = cookie.substring(cookieName.length + 1);
            return value === '';
        }
    }
    return true;
}

function createEmptyResultsDiv(){
    let emptyResultsDiv = document.createElement("div");
    emptyResultsDiv.classList.add('empty-chart');
    return emptyResultsDiv;
}

function createSealOfTheStateOfTennesseeImg(){
    let sealOfTheStateOfTennesseeImg = document.createElement("img");
    sealOfTheStateOfTennesseeImg.classList.add('tn-state-seal-background');
    sealOfTheStateOfTennesseeImg.src = "/img/sealOfTheStateOfTennessee.png";
    sealOfTheStateOfTennesseeImg.alt = "Image of the Seal of the State of Tennessee";
    return sealOfTheStateOfTennesseeImg;
}

function createEmptyResultsText(){
    let emptyResultsText = document.createElement("div");
    emptyResultsText.classList.add('empty-chart-message');
    emptyResultsText.textContent = "After browsing or searching for election results, your saved races will be displayed here.";
    return emptyResultsText;
}