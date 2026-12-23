var PrecinctsBuilt = [];

function BuildPrecincts(type, raceID, osn, countyID, party, ForMap) {
    //Determine Election Type and set Variables accordingly.
    var electionType = document.getElementById("hidElectionType");
    var target;
    switch (electionType.value) {
        case "General":
        case "Special":
            target = raceID + countyID + "0";
            //osn = "0";
            party = "0";
            if (ForMap) {
                target = "ForMap" + raceID;
            }
            break;
        case "Primary":
        case "Secondary":
            if (party == "") {
                target = raceID + countyID;
                party = "0";
            } else {
                target = raceID + countyID + party.trim();
            }
            if (ForMap) {
                target = "ForMap" + raceID + party.trim();
            }
            break;
    }

    if(PrecinctsBuilt[target + countyID] === undefined || PrecinctsBuilt[target + countyID] == null) {
        PrecinctsBuilt[target + countyID] = false;
    } else if (PrecinctsBuilt[target + countyID]) {
        Show_Div('#Precinct' + target);
        return;
    }

    var electionID = getUrlVars()["eid"];
    var results;
    if (electionID !== undefined && !isNaN(electionID) && electionID != "") {
        results = getValues(ServiceRoot + "ResultsAjax.svc/GetMapDataArchive?type=" +
        type + "&category=PREC" + "&raceID=" + raceID + "&osn=" + osn + "&county=" + countyID + "&party=" + party + "&electionID=" + electionID);
    } else {
        results = getValues(ServiceRoot + "ResultsAjax.svc/GetMapData?type=" +
        type + "&category=PREC" + "&raceID=" + raceID + "&osn=" + osn + "&county=" + countyID + "&party=" + party);
    }

    var rs_object = results["d"];
    var precincts = _.uniq(_.pluck(rs_object, "StatePrecinctID"));

    //Loop through each precinct in array, get vote count sums for
    // each county
    var latest_totals = {};
    latest_totals["County"] = [];
    precincts.forEach(function (entry) {
        dist_item = {};
        dist_item["StatePrecinctID"] = entry;
        //Look for records where precinct = entry
        y = _.where(rs_object, { "StatePrecinctID": entry });
        //Sum totals in each precinct.
        $.each(y, function (index, value) {
            //dist_total += parseInt(value.calcCandidateVotes);
            value.PartyClass = value.PartyName.indexOf(",") > -1 ? value.PartyName.substring(0, value.PartyName.indexOf(",")) : value.PartyName;
        });
        //dist_item["Total"] = dist_total;
        dist_item["PrecinctName"] = y[0].PrecinctName;
        dist_item["Results"] = y;
        latest_totals["CountyName"] = y[0].CountyName;
        latest_totals["County"].push(dist_item);
    });

    var dist_total = 0;
    rs_object.forEach(function (entry) {
        dist_total += parseInt(entry.calcCandidateVotes);
    });
    latest_totals["Total"] = dist_total;

    if (ForMap) {
        $('#Precinct' + target).setTemplateURL(ServiceRoot + 'Scripts/PrecinctLevelResultsForMap.htm');
        //$('#Precinct' + target).setTemplateURL('/Scripts/PrecinctLevelResultsForMap.htm');
    } else {
        $('#Precinct' + target).setTemplateURL(ServiceRoot + 'Scripts/PrecinctLevelResults.htm');
        //$('#Precinct' + target).setTemplateURL('/Scripts/PrecinctLevelResults.htm');
    }

    $('#Precinct' + target).processTemplate(latest_totals);
    Show_Div('#Precinct' + target);

    latest_totals["County"].forEach(function (precinct) {
        precinct.Results.forEach(function (cand) {
            var color = getColor(cand);

            var mynode;
            if (ForMap) {
                mynode = document.getElementById("candBarForMap" + cand.RaceID + cand.StatePrecinctID + cand.CandidateID);
            } else {
                 mynode = document.getElementById("candBar" + cand.RaceID + cand.StatePrecinctID + cand.CandidateID);
            }
            while (mynode.firstChild) { mynode.removeChild(mynode.firstChild); }
            if (ForMap) {
                $('#candBarForMap' + cand.RaceID + cand.StatePrecinctID + cand.CandidateID).jqbar({ label: '', value: round(cand.calcCandidatePercentage * 100, 2), barColor: color, barWidth: 25 });
            } else {
                $('#candBar' + cand.RaceID + cand.StatePrecinctID + cand.CandidateID).jqbar({ label: '', value: round(cand.calcCandidatePercentage * 100, 2), barColor: color, barWidth: 25 });
            }
        });
    });
    PrecinctsBuilt[target + countyID] = true;
}