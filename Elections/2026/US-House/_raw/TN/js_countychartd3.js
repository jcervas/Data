function generateCountyChart(allCountyStatuses, participatingCounties) {

    // Define dimensions for the SVG
    const width = 800;
    const height = 375;

    // Select the SVG element on the page
    const svg = d3.select("svg")
        .attr("viewBox", `0 0 ${width} ${height}`)  // Set initial viewBox
        .attr("preserveAspectRatio", "xMidYMid meet");  // Ensure the content is centered

    // Get the name of the currently selected county from the attribute "data-name"
    const selectedCountyName = document.getElementById("selectedCounty").getAttribute("data-name");

    // Function to handle county selection
    function selectCounty(countyElement, countyName) {
        // Update the current page's URL to reflect the selected county
        window.location.href = '?county=' + countyName;
        // Change the fill color of the selected county to yellow
        countyElement.style("fill", "yellow");
    }

    // Define legend data and colors
    const legendData = [
        {status: 'Selected County', color: '#F9ED00'},
        {status: 'Partially Complete', color: '#D9F9C9'},
        {status: 'Final Results', color: '#0A8801'},

    ];

    // Create an SVG group for the legend
    const legend = svg.append('g')
        .attr('class', 'legend')
        .attr('transform', 'translate(' + (width / 5.25) + ', 70) rotate(-6)'); // Adjust the X-coordinate for leftward movement

    // Create legend elements
    const legendItems = legend.selectAll('.legend-item')
        .data(legendData)
        .enter().append('g')
        .attr('class', 'legend-item')
        .attr('transform', (d, i) => 'translate(' + i * 175 + ', 0)'); // Adjust the separation between legend items

    // Add rectangles (color indicators) to the legend
    legendItems.append('rect')
        .attr('width', 20)
        .attr('height', 20)
        .attr('fill', d => d.color)
        .attr('stroke', 'black');

    // Add text labels to the legend
    legendItems.append('text')
        .attr('x', 30)
        .attr('y', 10)
        .attr('dy', '0.35em')
        .text(d => d.status)

    // Fetch and process Tennessee county boundaries JSON data
    d3.json("data/GeneralTennesseeMap.json").then(data => {

        // Convert the TopoJSON to a GeoJSON feature collection
        const tennessee = topojson.feature(data, data.objects.general_tennessee_map_object);
        // Set a projection to fit the Tennessee state boundaries within the defined width and height
        const projection = d3.geoAlbers().fitSize([width, height], tennessee);
        // Create a geographical path generator using the specified projection
        const path = d3.geoPath().projection(projection);

        // Bind each county in the GeoJSON data to a path element in the SVG
        svg.selectAll("path")
            .data(tennessee.features)
            .enter()
            .append("path")
            .attr("class", "county")
            .attr("d", path) // Set the "d" attribute using the path generator
            .attr("fill", (d) => {
                const statusData = allCountyStatuses[d.properties.NAME];
                // Check if the county is the selected one and set the fill color accordingly
                if (d.properties.NAME === selectedCountyName) {
                    return "#F9ED00"; // Fill the selected county with yellow
                } else if (statusData && statusData.status) {
                    switch (statusData.status) {
                        case 'No Results Entered':
                            return "#CCCCCC";
                        case 'Incomplete':
                            return "#D9F9C9";
                        case 'Final Results':
                            return "#0A8801";
                        default:
                            // Default color for unknown status
                            return "#CCCCCC";
                    }
                } else {
                    // Default color for counties without status information
                    return "#CCCCCC";
                }
            })
            .on("mouseover", function (event, d) {
                // Handle the mouseover event for a county
                const [x, y] = d3.pointer(event);
                const countyName = d.properties.NAME;
                // Show the tooltip with the county name and adjust its position
                d3.select("#tooltip")
                    .style("left", (x + 10) + "px")
                    .style("top", (y - 20) + "px")
                    .style("opacity", 1)
                    .html(`<strong>${countyName}</strong>`);
                const currentColor = d3.select(this).attr("fill");
                // Check if the county is not the selected one before changing its color
                if (countyName !== selectedCountyName && participatingCounties.includes(countyName)) {
                    // Store the original color in a custom attribute
                    d3.select(this).attr("original-fill", currentColor);
                    // Lighten the color on mouseover
                    d3.select(this).style("fill", d3.color(currentColor).darker(0.5));
                }
            })
            .on("mouseout", function (d) {
                // Revert to the original color on mouseout
                const originalColor = d3.select(this).attr("original-fill");
                d3.select(this).style("fill", originalColor);
                // Hide the tooltip
                d3.select("#tooltip").style("opacity", 0);
            })
            .on('click', function (event, d) {
                // Handle the click event for a county
                const countyName = d.properties.NAME;
                if (participatingCounties.includes(countyName)) {
                    // Invoke the selectCounty function upon click
                    selectCounty(d3.select(this), countyName);
                }
            });

        function adjustViewBox() {
            const aspect = width / height;
            const newWidth = svg.node().getBoundingClientRect().width;
            const newHeight = newWidth / aspect;
            svg.attr("height", newHeight);
        }
        adjustViewBox(); // Adjust the viewBox immediately upon script run
        // Adjust viewBox on window resize
        window.addEventListener("resize", adjustViewBox);
    });
}