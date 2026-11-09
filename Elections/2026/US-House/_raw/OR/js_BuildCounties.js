var built = [];

function BuildCounty(type, raceID, osn, party) {
    //Determine Election Type and set Variables accordingly.
    var electionType = document.getElementById("hidElectionType");
    var target;
    switch (electionType.value) {
        case "General":
        case "Special":
            target = raceID;
            osn = "0";
            party = "0";
            break;
        case "Primary":
        case "Secondary":
            target = raceID + party.trim();
            break;
    }
    if (party == "") { party = "0"; }
    
    if (built[target] === undefined) {
        built[target] = false;
    }else if (built[target]) {
        Show_Div('#County' + target);
        return;
    }
    var electionID = getUrlVars()["eid"];
    var results;
    if (electionID !== undefined && !isNaN(electionID) && electionID != "") {
        results = getValues(ServiceRoot + "ResultsAjax.svc/GetMapDataArchive?type=" +
        type + "&category=CTY" + "&raceID=" + raceID + "&osn=" + osn + "&county=0&party=" + party + "&electionID=" + electionID);
    } else {
        results = getValues(ServiceRoot + "ResultsAjax.svc/GetMapData?type=" +
        type + "&category=CTY" + "&raceID=" + raceID + "&osn=" + osn + "&county=0&party=" + party);
    }

    var rs_object = results["d"];
    var counties = _.uniq(_.pluck(rs_object, "CountyID"));
    var candidates = _.uniq(_.pluck(rs_object, "calcCandidate"));

    //  Build object where candidates are grouped by county
    var cands_by_county = [];
    counties.forEach(function (dist) {
        distinct_counties = _.where(rs_object, { "CountyID": dist });
        p = [];
        $.each(distinct_counties, function (key, value) {
            p.push(value);
        });
        cands_by_county.push(p);
    });

    // Loop through each county in array, get vote count sums for
    //   each party in the county
    var latest_totals = [];
    var count = 0;
    counties.forEach(function (entry) {
        dist_item = {};
        dist_item["CountyID"] = entry.trim();
        // Look for records where county= entry
        // Loop through parties
        var dist_total = 0;
        var totalPrecincts = 0;
        var precinctsReporting = 0;
        //var precinctsPartial = 0;
        y = _.where(rs_object, { "CountyID": entry.trim() });
        // Sum up VoteCount in each county
        $.each(y, function (index, value) {
            dist_total += parseInt(value.calcCandidateVotes);
            //totalPrecincts += parseInt(value.TotalPrecincts);
            //precinctsReporting += parseInt(value.PrecinctsReporting);
            //precinctsPartial += parseInt(value.PrecinctsPartial);
            value.PartyClass = value.PartyName.indexOf(",") > -1 ? value.PartyName.substring(0, value.PartyName.indexOf(",")) : value.PartyName;
        });
        dist_item["Total"] = dist_total;
        dist_item["CountyName"] = y[0].CountyName;
        dist_item["PrecinctsReporting"] = y[0].PrecinctsReporting;
        //dist_item["PrecinctsPartial"] = precinctsPartial;
        dist_item["TotalPrecincts"] = y[0].TotalPrecincts;
        //Save race info for precincts.
        dist_item["RaceID"] = raceID;
        dist_item["PartyCode"] = party;
        dist_item["OSN"] = y[0].OfficeSeqNo;
        dist_item["Type"] = type;
        dist_item["Results"] = y;
        dist_item["IsCountywide"] = y[0].IsCountywide;
        if (count % 2 == 1) {
            dist_item["Class"] = "county-results-odd";
        } else {
            dist_item["Class"] = "county-results";
        }
        latest_totals.push(dist_item);
        count += 1;
    });
    $('#County' + target).setTemplateURL(ServiceRoot + '/Scripts/CountyLevelResults.htm');
    //$('#County' + target).setTemplateURL('/Scripts/CountyLevelResults.htm');
    $('#County' + target).processTemplate(latest_totals);
    Show_Div('#County' + target);

    latest_totals.forEach(function (county) {
        county.Results.forEach(function (cand) {
            var color = getColor(cand);

            var mynode = document.getElementById("candBar" + cand.CountyID + cand.RaceID + cand.CandidateID);
            while (mynode.firstChild) { mynode.removeChild(mynode.firstChild); }
            $('#candBar' + cand.CountyID + cand.RaceID + cand.CandidateID).jqbar({ label: '', value: round(cand.calcCandidatePercentage * 100, 2), barColor: color, barWidth: 25 });
        });
    });
    built[target] = true;
}

function getColor(Candidate) {
    var color;
    switch (Candidate.PartyCode) {
        case "REP":
            color = "#9C4A3D";
            break;
        case "DEM":
            color = "#424B5B";
            break;
        case "IND":
            color = "#006699";
            break;
        case "NON":
            color = "#3A8F6B";
            break;
        case "LBT":
            color = "#B77A18";
            break;
        case "WFP":
            color = "#004b8d";
            break;
        case "PRO":
            color = "#01796F";
            break;
        case "PGP":
            color = "#143F11";
            break;
        case "INC":
            color = "#3A8F6B";
            break;
        case "CON":
            color = "#725D51";
            break;
        default:
            if (Candidate.CandidateID == "1") {
                color = "#76DC56";
            } else if (Candidate.CandidateID == "2") {
                color = "#D40B27";
            } else if (Candidate.CandidateID == "9901") {
                color = "#939393";
            } else {
                color = "#725D51";
            }
    }
    return color;
}