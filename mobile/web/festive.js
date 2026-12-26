// Christmas and New Year art on the page shown before Flutter starts (#1273).
// Same dates and picture as lib/src/core/festive_look.dart and festive_art.dart.
(function () {
  var host = document.getElementById('mayos-loading');
  if (!host) return;
  try {
    if (window.localStorage.getItem('mayos.festive.off') === '1') return;
  } catch (_) {
    // Unreadable storage: the dates decide.
  }

  var now = new Date();
  var day = now.getFullYear() * 10000 + (now.getMonth() + 1) * 100 + now.getDate();
  if (day < 20261220 || day > 20270115) return;
  var newYear = day >= 20261231 && day <= 20270102;

  var NS = 'http://www.w3.org/2000/svg';
  var width = window.innerWidth;
  var height = window.innerHeight;
  var svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('id', 'mayos-festive');
  svg.setAttribute('data-season', newYear ? 'new-year' : 'christmas');
  svg.setAttribute('width', width);
  svg.setAttribute('height', height);

  function add(name, attributes) {
    var node = document.createElementNS(NS, name);
    Object.keys(attributes).forEach(function (key) {
      node.setAttribute(key, attributes[key]);
    });
    svg.appendChild(node);
  }

  function scatter(seed) {
    var value = Math.sin(seed) * 43758.5453;
    return value - Math.floor(value);
  }

  if (newYear) {
    [[0.205, 0.2, 56, 16, '#E9B949'], [0.77, 0.145, 74, 20, '#E9B949'],
      [0.845, 0.345, 38, 14, '#F5F5F4'], [0.15, 0.39, 30, 12, '#F5F5F4']
    ].forEach(function (burst) {
      var inner = burst[2] * 0.35;
      for (var i = 0; i < burst[3]; i++) {
        var angle = 0.1 + 2 * Math.PI * i / burst[3];
        var end = i % 2 ? burst[2] : inner + (burst[2] - inner) * 0.55;
        add('line', {
          x1: burst[0] * width + inner * Math.cos(angle),
          y1: burst[1] * height + inner * Math.sin(angle),
          x2: burst[0] * width + end * Math.cos(angle),
          y2: burst[1] * height + end * Math.sin(angle),
          stroke: burst[4], 'stroke-width': 2.5, 'stroke-linecap': 'round'
        });
      }
    });
  } else {
    for (var flake = 1; flake <= 70; flake++) {
      add('circle', {
        cx: scatter(flake * 12.9898) * width,
        cy: scatter(flake * 78.233) * height,
        r: [1.5, 2, 2.5, 3.5][flake % 4],
        fill: '#FFFFFF', opacity: [0.35, 0.55, 0.8][flake % 3]
      });
    }
  }

  var swags = Math.max(2, Math.round(width / 195));
  var swag = width / swags;
  var wire = 'M0 6';
  for (var s = 0; s < swags; s++) {
    wire += 'Q' + (s + 0.5) * swag + ' 36 ' + (s + 1) * swag + ' 6';
  }
  add('path', {d: wire, fill: 'none', stroke: '#6B6B72', 'stroke-width': 2});
  var colors = newYear
    ? ['#E9B949', '#F5F5F4', '#E9B949'] : ['#E0314A', '#E9B949', '#34A36B'];
  var count = Math.max(2, Math.floor(width / 39));
  for (var b = 0; b < count; b++) {
    var x = 20 + b * (width - 40) / (count - 1);
    var t = (x % swag) / swag;
    var y = 6 + 60 * t * (1 - t);
    var color = colors[b % 3];
    add('path', {d: 'M' + x + ' ' + y + 'v7', stroke: '#6B6B72', 'stroke-width': 2});
    if (b % 3 === 1) {
      add('circle', {cx: x, cy: y + 15, r: 8, fill: color});
      add('circle', {cx: x, cy: y + 15, r: 5.28, fill: 'none', stroke: '#141414', 'stroke-opacity': 0.45});
      add('circle', {cx: x, cy: y + 15, r: 2.08, fill: '#141414'});
    } else {
      add('circle', {cx: x, cy: y + 13, r: 11, fill: color, opacity: 0.16});
      add('ellipse', {cx: x, cy: y + 13, rx: 5, ry: 7.5, fill: color});
    }
  }
  host.insertBefore(svg, host.firstChild);
})();
