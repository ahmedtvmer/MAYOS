// New Year art on the page shown before Flutter starts (#1273).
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
  if (day < 20261226 || day > 20270110) return;

  var NS = 'http://www.w3.org/2000/svg';
  var width = window.innerWidth;
  var height = window.innerHeight;
  var svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('id', 'mayos-festive');
  svg.setAttribute('data-season', 'new-year');
  svg.setAttribute('width', width);
  svg.setAttribute('height', height);

  function add(name, attributes, parent) {
    var node = document.createElementNS(NS, name);
    Object.keys(attributes).forEach(function (key) {
      node.setAttribute(key, attributes[key]);
    });
    (parent || svg).appendChild(node);
    return node;
  }

  function scatter(seed) {
    var value = Math.sin(seed) * 43758.5453;
    return value - Math.floor(value);
  }

  for (var flake = 1; flake <= 70; flake++) {
    add('circle', {
      cx: scatter(flake * 12.9898) * width,
      cy: scatter(flake * 78.233) * height,
      r: [1.5, 2, 2.5, 3.5][flake % 4],
      fill: '#FFFFFF', opacity: [0.35, 0.55, 0.8][flake % 3]
    });
  }

  var swags = Math.max(2, Math.round(width / 195));
  var swag = width / swags;
  var wire = 'M0 6';
  for (var s = 0; s < swags; s++) {
    wire += 'Q' + (s + 0.5) * swag + ' 36 ' + (s + 1) * swag + ' 6';
  }
  add('path', {d: wire, fill: 'none', stroke: '#6B6B72', 'stroke-width': 2});
  var colors = ['#E0314A', '#E9B949', '#34A36B'];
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

  // Snow and the hat on the logo, over the image. The page's CSS keeps this
  // SVG's origin in the middle, like the image, when the page height changes.
  // The size rule is the page's own; the mark is 1.338/480 of it per unit.
  var logo = Math.min(120, Math.max(72, Math.min(width * 0.42, height * 0.22)));
  var unit = logo * 1.338 / 480;
  var dress = document.createElementNS(NS, 'svg');
  dress.setAttribute('id', 'mayos-festive-logo');
  dress.setAttribute('width', 1);
  dress.setAttribute('height', 1);
  var mark = add('g', {
    transform: 'translate(' + (-256 * unit) + ' ' +
        (-logo / 2 - 136 * unit) + ') scale(' + unit + ')'
  }, dress);
  add('path', {fill: '#F5F7FA', d: 'M102 175.8C95 114.9 193 114.9 186 175.8C176.7 196.8 167.3 196.8 158 175.8C148.7 184.2 139.3 184.2 130 175.8C120.7 205.2 111.3 205.2 102 175.8ZM54 217.2C47 176.6 113 176.6 106 217.2C100.2 231.2 94.4 231.2 88.7 217.2C82.9 222.8 77.1 222.8 71.3 217.2C65.6 236.8 59.8 236.8 54 217.2ZM406 217.2C399 176.6 465 176.6 458 217.2C452.2 231.2 446.4 231.2 440.7 217.2C434.9 222.8 429.1 222.8 423.3 217.2C417.6 236.8 411.8 236.8 406 217.2Z'}, mark);
  var hat = add('g', {transform: 'translate(371 144.4) rotate(12) scale(.7018)'}, mark);
  add('path', {fill: '#D9152F', d: 'M-80 0C-70-86-20-150 52-140 112-132 142-92 138-46 116-76 92-74 80 0Z'}, hat);
  add('rect', {x: -96, y: -20, width: 192, height: 48, rx: 24, fill: '#FFFFFF', stroke: '#C9C4BD', 'stroke-width': 5}, hat);
  add('circle', {cx: 138, cy: -34, r: 28, fill: '#FFFFFF', stroke: '#C9C4BD', 'stroke-width': 5}, hat);
  host.appendChild(dress);
})();
