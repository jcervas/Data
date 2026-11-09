if (typeof document !== 'undefined') {
    document.addEventListener("DOMContentLoaded", function() {
        let elements = document.querySelectorAll('.chart-container');
        elements.forEach((elem) => {
            let raceId = elem.getAttribute("data-race");
            let chartId = `chart-${raceId}`;
            let candidates = JSON.parse(document.getElementById(chartId).dataset.candidates);
            generateBarChart(`#${chartId}`, candidates, raceId);
        });
    });

    document.addEventListener("DOMContentLoaded", function() {
        let elements = document.querySelectorAll('.judicial-retention-chart-container');
        elements.forEach((elem) => {
            let raceId = elem.getAttribute("data-race").replace(/ /g, '_');
            let chartId = `chart-${raceId}`;
            let candidates = JSON.parse(document.getElementById(chartId).dataset.candidates);
            generateJudicialRetentionBarChart(`#${chartId}`, candidates, raceId);
        });
    });
}

function generateBarChart(containerId, candidates, raceId) {

    let raceIsFinalized = false;
    let unofficialIndicator = document.querySelector('.' + raceId + '-unofficial-indicator-text');
    if (unofficialIndicator != null && unofficialIndicator.classList.contains('race-is-finalized')) {
        raceIsFinalized = true;
        let chartContainer = document.querySelector(containerId);
        chartContainer.classList.add('chart-container-green-border');
        unofficialIndicator.style.color = "#105E06";
    }

    let margin = { top: 40, right: 90, bottom: 30, left: 20 };
    let barHeight = 20;
    let spacing = 40;
    let width = 800;
    let height = (candidates.length * (barHeight + spacing)) + margin.top + margin.bottom;
    let tooltip = d3.select(".tooltip");

    let svg = d3.select(containerId).append("svg")
        .attr("viewBox", `0 0 ${width + margin.left + margin.right} ${height - 22}`)
        .append("g")
        .attr("transform", `translate(${margin.left},${margin.top})`);

    let maxVotes = Math.max(...candidates.map(c => c.votes), 1);
    let xScale = d3.scaleLinear()
        .domain([0, maxVotes])
        .range([0, width]);

    candidates.sort((a, b) => b.votes - a.votes);

    let raceWinner = candidates[0].name;
    let votePercentages = calculateVotePercentages(candidates);

    candidates.forEach((candidate, i) => {

        let votes = candidate.votes;
        let party = candidate.party;
        let name = candidate.name;
        let yPosition = i * (barHeight + 40);
        let barClass;

        if (candidate.name === 'Yes') {
            barClass = 'yes';
        } else if (candidate.name === 'No') {
            barClass = 'no';
        } else {
            barClass = party.toLowerCase();
        }

        let text = svg.append("text")
            .attr("class", "bar-label")
            .attr("x", 0)
            .attr("y", yPosition - 10)
            .attr("dy", ".25em")
            .text(() =>
                Array.from(party)[0] === undefined
                    ? name + " - " + votes.toLocaleString()
                    : name + " (" + Array.from(party)[0] + ") - " + votes.toLocaleString()
            );

        if (raceIsFinalized && name === raceWinner) {
            svg.append("text")
                .attr("class", "checkmark")
                .attr("x", text.node().getComputedTextLength() + 10)
                .attr("y", yPosition - 10)
                .attr("dy", ".25em")
                .text("✔")
                .style("fill", "#136506");
        }

        svg.append("rect")
            .attr("class", `bar ${barClass}`)
            .attr("fill", () => {
                if (party === "Republican") {
                    return "#E31937";
                } else if (party === "Democratic") {
                    return "#005DAA";
                } else if (name === "Yes") {
                    return "#d17223";
                } else if (name === "No") {
                    return "#595959";
                } else {
                    return "#FBBF36";
                }
            })
            .attr("x", 0)
            .attr("y", yPosition)
            .attr("height", barHeight)
            .on("mouseover", function () {
                let rect = this.getBoundingClientRect();
                tooltip.style("opacity", 1)
                    .text(`${name}: ${party} | Votes: ${votes.toLocaleString()}`)
                    .style("left", `${rect.x + rect.width / 2}px`)
                    .style("top", `${rect.y + window.scrollY - 45}px`);
            })
            .on("mouseout", function () {
                tooltip.style("opacity", 0);
            })
            .transition()
            .duration(200)
            .attr("width", () => {
                const scaledWidth = xScale(votes);
                // if the vote total is 0 set the bar width to 3 pixels
                return scaledWidth > 0 ? Math.max(scaledWidth, 3) : 3;
            });

        svg.append("text")
            .attr("class", "vote-total-label")
            .attr("x", xScale(votes) + 5)
            .attr("y", yPosition + barHeight / 2)
            .attr("dy", ".35em")
            .text(votePercentages[i])
            .transition()
            .duration(1000);
    });
}

function generateJudicialRetentionBarChart(containerId, candidates, raceId) {

    let unofficialIndicator = document.querySelector('.' + raceId + '-unofficial-indicator-text');
    if (unofficialIndicator != null && unofficialIndicator.classList.contains('race-is-finalized')) {
        let chartContainer = document.querySelector(containerId);
        chartContainer.classList.add('chart-container-green-border');
        unofficialIndicator.style.color = "#136506";
    }

    let margin = { top: 40, right: 90, bottom: 30, left: 20 };
    let barHeight = 20;
    let spacing = 36;
    let width = 800;
    let height = (candidates.length * ((barHeight*2) + spacing)) + margin.top + margin.bottom;
    let tooltip = d3.select(".tooltip");

    let svg = d3.select(containerId).append("svg")
        .attr("viewBox", `0 0 ${width + margin.left + margin.right} ${height}`)
        .append("g")
        .attr("transform", `translate(${margin.left},${margin.top})`);

    candidates.forEach((candidate, i) => {

        let retainVotes = candidate.retainVotes;
        let replaceVotes = candidate.replaceVotes;
        let totalVotes = retainVotes + replaceVotes;
        let votePercentages = calculateVotePercentages([
            { votes: retainVotes },
            { votes: replaceVotes }
        ]);
        let xScale = d3.scaleLinear()
            .domain([0, totalVotes > 0 ? totalVotes : 1])
            .range([0, width]);
        let name = candidate.name;
        let formattedCandidateName = formatName(name);
        let formattedChartID = formatName(containerId);
        let formattedClassName = formattedChartID + formattedCandidateName;
        let yPosition = i * (barHeight + 65);

        svg.append("text")
            .attr("class", `bar-label ${formattedClassName}-bar-label`)
            .attr("x", 0)
            .attr("y", yPosition - 5)
            .text(name);

        svg.append("rect")
            .attr("class", `bar ${formattedClassName}-retain`)
            .attr("fill", () => "#d17223" )
            .attr("x", 0)
            .attr("y", yPosition)
            .attr("height", barHeight)
            .on("mouseover", function () {
                let rect = this.getBoundingClientRect();
                tooltip.style("opacity", 1)
                    .text(`${name} | Retain Votes: ${retainVotes.toLocaleString()}`)
                    .style("left", `${rect.x + rect.width / 2}px`)
                    .style("top", `${rect.y + window.scrollY - 45}px`);
            })
            .on("mouseout", function () {
                tooltip.style("opacity", 0);
            })
            .transition()
            .duration(200)
            .attr("width", () => {
                const scaledWidth = xScale(retainVotes);
                // if the vote total is 0 set the bar width to 3 pixels
                return scaledWidth > 0 ? Math.max(scaledWidth, 3) : 3;
            });

        svg.append("rect")
            .attr("class", `bar bar-replace ${formattedClassName}-replace`)
            .attr("fill", () => "#595959" )
            .attr("x", 0)
            .attr("y", yPosition + barHeight + 10)
            .attr("height", barHeight)
            .on("mouseover", function () {
                let rect = this.getBoundingClientRect();
                tooltip.style("opacity", 1)
                    .text(`${name} | Replace Votes: ${replaceVotes.toLocaleString()}`)
                    .style("left", `${rect.x + rect.width / 2}px`)
                    .style("top", `${rect.y + window.scrollY - 45}px`);
            })
            .on("mouseout", function () {
                tooltip.style("opacity", 0);
            })
            .transition()
            .duration(200)
            //.attr("width", xScale(replaceVotes))
            .attr("width", () => {
                const scaledWidth = xScale(replaceVotes);
                // if the vote total is 0 set the bar width to 3 pixels
                return scaledWidth > 0 ? Math.max(scaledWidth, 3) : 3;
            })
            .attr("y", yPosition + barHeight + 10);


        svg.append("text")
            .attr("class", `vote-total-label ${formattedClassName}-retain-vote-total-label`)
            .attr("x", xScale(retainVotes) + 5)
            .attr("y", yPosition + barHeight / 2)
            .attr("dy", ".35em")
            .text(votePercentages[0])
            .transition()
            .duration(1000);

        svg.append("text")
            .attr("class", `vote-total-label ${formattedClassName}-replace-vote-total-label`)
            .attr("x", xScale(replaceVotes) + 5)
            .attr("y", yPosition + barHeight + 40 / 2)
            .attr("dy", ".35em")
            .text(votePercentages[1])
            .transition()
            .duration(1000);
    });
}

function initializeFollowingPageServerSentEvent(){
    let eventSource = new EventSource('/server-sent-events/following')
    listenForEvents(eventSource);
}

function initializeStatewideServerSentEvent(categoryGroup){
    let eventSource = new EventSource('/server-sent-events/'+categoryGroup);
    listenForEvents(eventSource)
}

function initializeCountyServerSentEvent(county) {
    let eventSource = new EventSource('/server-sent-events/results-by-county/'+county);
    listenForEvents(eventSource);
}

function initializeResultsByDistrictServerSentEvent(districtPage, districtNumber){
    let eventSource = new EventSource('/server-sent-events/district/' + districtPage + '/' + districtNumber)
    listenForEvents(eventSource);
}

if(typeof localStorage !== 'undefined' && typeof document !== 'undefined' && localStorage.getItem('lastUpdatedEventTime')){
    document.getElementById('lastUpdatedTimestamp').innerHTML = 'Last Updated: ' + localStorage.getItem('lastUpdatedEventTime');
}

function listenForEvents(eventSource) {
    // Add listeners for the event types
    eventTypes.forEach(eventType => {
        eventSource.addEventListener(eventType, event => {
            updateChartBasedOnEvent(event);
        });
    });

    eventSource.addEventListener('lastUpdatedTimestamp', event => {
        if (event.data !== '') {
            document.getElementById('lastUpdatedTimestamp').innerHTML = 'Last Updated: ' + event.data;
            localStorage.setItem('lastUpdatedEventTime', event.data);
        } else {
            document.getElementById('lastUpdatedTimestamp').innerHTML = '';
            localStorage.removeItem('lastUpdatedEventTime');
        }
    });

    // Add listeners for judicial event types, if defined
    if (typeof judicialEventTypes !== 'undefined') {
        judicialEventTypes.forEach(eventType => {
            eventSource.addEventListener(eventType, event => {
                updateJudicialRetentionChartBasedOnEvent(event);
            });
        });

        eventSource.addEventListener('lastUpdatedTimestamp', event => {
            if (event.data !== '') {
                document.getElementById('lastUpdatedTimestamp').innerHTML = 'Last Updated: ' + event.data;
                localStorage.setItem('lastUpdatedEventTime', event.data);
            } else {
                document.getElementById('lastUpdatedTimestamp').innerHTML = '';
                localStorage.removeItem('lastUpdatedEventTime');
            }
        });
    }
}


function updateChartBasedOnEvent(event){

    let candidates = JSON.parse(event.data);
    let width = 800;
    let tooltip = d3.select(".tooltip");
    let chartID = generateChartID(candidates[0].chartName);
    let maxVotes = Math.max(...candidates.map(c => c.votes), 1);
    let xScale = d3.scaleLinear()
        .domain([0, maxVotes])
        .range([0, width]);

    // by sorting the data first, we can arrange the bars in the chart
    // this particular sort is descending
    candidates.sort((a, b) => b.votes - a.votes);
    let votePercentages = calculateVotePercentages(candidates);

    let svg = d3.select(chartID).select("svg");

    let textLabels = svg.selectAll("text.bar-label")
        .data(candidates);

    textLabels.enter()
        .append("text")
        .merge(textLabels)
        .transition()
        .duration(0)
        .text((d) =>
	    Array.from(d.party)[0] === undefined
	        ? d.name + " - " + d.votes.toLocaleString()
	        : d.name + " (" + d.party[0] + ")" + " - " + d.votes.toLocaleString()
	);

    textLabels.exit().remove();

    let bars = svg.selectAll(".bar")
        .data(candidates);

    bars.enter()
        .append("rect")
        .merge(bars)
        .on("mouseover", function (event, d)  {
            let rect = this.getBoundingClientRect();
            tooltip.style("opacity", 1)
                .text(d.name + ': ' + d.party + ' | ' + 'Votes: ' + d.votes.toLocaleString())
                .style("left", `${rect.x + rect.width / 2}px`)
                .style("top", `${rect.y + window.scrollY - 45}px`);
        })
        .on("mouseout", function () {
            tooltip.style("opacity", 0);
        })
        .transition()
        .duration(1000)
        //.attr("width", (d) => xScale(d.votes))
        .attr("width", (d) => {
            const scaledWidth = xScale(d.votes);
            // if the vote total is 0 set the bar width to 3 pixels
            return scaledWidth > 0 ? Math.max(scaledWidth, 3) : 3;
        })
        .attr("fill", (d) => {
            if (d.party === "Republican") {
                return "#E31937";
            } else if (d.party === "Democratic") {
                return "#005DAA";
            } else if (d.name === "Yes") {
                return "#d17223";
            } else if (d.name === "No") {
                return "#595959";
            } else {
                return "#FBBF36";
            }
        });

    bars.exit().remove();

    let voteTotalLabels = svg.selectAll("text.vote-total-label")
        .data(candidates);

    voteTotalLabels.enter()
        .append("text")
        .merge(voteTotalLabels)
        .transition()
        .duration(1500)
        .attr("x", (d) => xScale(d.votes) + 5)
        .text((d, i) => votePercentages[i])

    voteTotalLabels.exit().remove();
}

function updateJudicialRetentionChartBasedOnEvent(event){

    let candidates = JSON.parse(event.data);
    let width = 800;
    let tooltip = d3.select(".tooltip");

    candidates.forEach((candidate) => {

        let name  = candidate.name;
        let chartID = generateChartID(candidate.chartName);
        let formattedCandidateName = formatName(name);
        let formattedChartID = formatName(chartID);
        let formattedClassName = formattedChartID + formattedCandidateName;
        let retainVotes = candidate.retainVotes;
        let replaceVotes = candidate.replaceVotes;
        let votePercentages = calculateVotePercentages([
            { votes: retainVotes },
            { votes: replaceVotes }
        ]);
        let totalVotes = retainVotes + replaceVotes;
        let xScale = d3.scaleLinear()
            .domain([0, totalVotes > 0 ? totalVotes : 1])
            .range([0, width]);
        let svg = d3.select(chartID).select("svg");

        let textLabels = svg.selectAll(`text.${formattedClassName}-bar-label`)
            .data([candidate]);

        textLabels.enter()
            .append("text")
            .merge(textLabels)
            .transition()
            .duration(0)
            .text(candidate.name);

        textLabels.exit().remove();

        let retainBars = svg.selectAll(`rect.${formattedClassName}-retain`)
            .data([candidate]);

        retainBars.enter()
            .append("rect")
            .merge(retainBars)
            .on("mouseover", function () {
                let rect = this.getBoundingClientRect();
                tooltip.style("opacity", 1)
                    .text(candidate.name + ' | Retain Votes: ' + candidate.retainVotes.toLocaleString()) // why aren't we using just retainVotes here?
                    .style("left", `${rect.x + rect.width / 2}px`)
                    .style("top", `${rect.y + window.scrollY - 45}px`);
            })
            .on("mouseout", function () {
                tooltip.style("opacity", 0);
            })
            .transition()
            .duration(1000)
            .attr("width", () => {
                const scaledWidth = xScale(candidate.retainVotes); // why aren't we using just retainVotes here?
                // if the vote total is 0 set the bar width to 3 pixels
                return scaledWidth > 0 ? Math.max(scaledWidth, 3) : 3;
            })
            .attr("fill", () => "#d17223" );

        retainBars.exit().remove();

        let replaceBars = svg.selectAll(`rect.${formattedClassName}-replace`)
            .data([candidate]);

        replaceBars.enter()
            .append("rect")
            .merge(replaceBars)
            .on("mouseover", function () {
                let rect = this.getBoundingClientRect();
                tooltip.style("opacity", 1)
                    .text(candidate.name + ' | Replace Votes: ' + candidate.replaceVotes.toLocaleString()) // why aren't we using just replaceVotes here?
                    .style("left", `${rect.x + rect.width / 2}px`)
                    .style("top", `${rect.y + window.scrollY - 45}px`);
            })
            .on("mouseout", function () {
                tooltip.style("opacity", 0);
            })
            .transition()
            .duration(1000)
            .attr("width", () => {
                const scaledWidth = xScale(candidate.replaceVotes); // why aren't we using just replaceVotes here?
                // if the vote total is 0 set the bar width to 3 pixels
                return scaledWidth > 0 ? Math.max(scaledWidth, 3) : 3;
            })
            .attr("fill", () => "#595959" );

        retainBars.exit().remove();

        let retainVoteTotalLabel = svg.selectAll(`text.${formattedClassName}-retain-vote-total-label`)
            .data([candidate]);

        retainVoteTotalLabel.enter()
            .append("text")
            .merge(retainVoteTotalLabel)
            .transition()
            .duration(1500)
            .attr("x", xScale(candidate.retainVotes) + 5) // why aren't we using just retainVotes here?
            // Leaving this here until I can test with a Judicial set
            // For some reason, we're using "candidate.retainVotes" and not "retainVotes"
            // I want to make sure there's no real rhyme or reason behind this before deleting
            //.text(candidate.retainVotes.toLocaleString())
            .text(votePercentages[0]);

        retainVoteTotalLabel.exit().remove();

        let replaceVoteTotalLabel = svg.selectAll(`text.${formattedClassName}-replace-vote-total-label`)
            .data([candidate]);

        replaceVoteTotalLabel.enter()
            .append("text")
            .merge(replaceVoteTotalLabel)
            .transition()
            .duration(1500)
            .attr("x", xScale(candidate.replaceVotes) + 5) // why aren't we using just replaceVotes here?
            // Leaving this here until I can test with a Judicial set
            // For some reason, we're using "candidate.replaceVotes" and not "replaceVotes"
            // I want to make sure there's no real rhyme or reason behind this before deleting
            //.text(candidate.replaceVotes.toLocaleString())
            .text(votePercentages[1]);

        replaceVoteTotalLabel.exit().remove();
    })

}

function generateChartID(chartID) {
    return `${chartID}`;
}

function formatName(name) {
    // Remove special characters, spaces, and convert to lowercase
    return name.replace(/[^\w\s]/gi, '').replace(/\s+/g, '').replace(/_/g, '').toLowerCase();
}

function calculateVotePercentages(candidates) {
    let totalVotes = candidates.reduce((total, candidate) => total + Number(candidate.votes), 0);

    if (totalVotes <= 0) {
        return candidates.map(() => '0%');
    }

    let percentages = candidates.map((candidate, index) => {
        let exactHundredths = (Number(candidate.votes) / totalVotes) * 10000;
        let roundedDownHundredths = Math.floor(exactHundredths);

        return {
            index,
            votes: Number(candidate.votes),
            roundedDownHundredths,
            remainder: exactHundredths - roundedDownHundredths
        };
    });

    let remainingHundredths = 10000 - percentages.reduce((total, percentage) => total + percentage.roundedDownHundredths, 0);

    percentages
        .sort((a, b) => b.remainder - a.remainder || a.index - b.index)
        .slice(0, remainingHundredths)
        .forEach((percentage) => {
            percentage.roundedDownHundredths += 1;
        });

    return percentages
        .sort((a, b) => a.index - b.index)
        .map((percentage) => {
            if (percentage.votes <= 0) {
                return '0%';
            }
            return (percentage.roundedDownHundredths / 100).toFixed(2) + '%';
        });
}

if (typeof module !== 'undefined') {
    module.exports = {
        calculateVotePercentages
    };
}

// eventSource.onopen = (e) => {
//     console.log("Connection has been made.");
// };

// eventSource.onerror = (err) => {
//     console.error("EventSource failed: ", err);
// };
