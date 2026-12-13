(function () {
	const IS_TIBIAMAPS_IO = location.origin === 'https://tibiamaps.io';
	const IS_LOCALHOST =
		location.hostname === 'localhost' || location.hostname === '127.0.0.1';
	const URL_PREFIX = 'https://tibiamaps.github.io/tibia-map-data/';
	const PATH_PREFIX = IS_TIBIAMAPS_IO ? '/' : '';
	const IMAGE_URL_PREFIX = `${PATH_PREFIX}_img/marker-icons/`;

	const ZOOM_SCALES = [1, 2, 7, 20, 40];
	// Keep in sync with https://tibiamaps.github.io/tibia-map-data/bounds.json,
	// adding `256` for `xMax` and `yMax`.
	const MAP_BOUNDS = { xMin: 31744, xMax: 34304, yMin: 30976, yMax: 33024 };
	const DRAG_THRESHOLD_PIXELS = 2;

	let KNOWN_TILES = null;
	const fetchKnownTiles = async function () {
		try {
			const res = await fetch(URL_PREFIX + 'mapper/tiles.json');
			if (res.ok) {
				const data = await res.json();
				KNOWN_TILES = new Set(data);
				draw();
			}
		} catch (error) {}
	};
	fetchKnownTiles();

	// State variables (all Y values are positive).
	let centerX = 32368;
	let centerY = 32198;
	let currentFloor = 7;
	let zoomLevel = 0;
	let exivaEnabled = false;
	let markersEnabled = true;
	let areasEnabled = false;
	let gridEnabled = false;
	let isColorMap = true;
	let pseudoFullscreenEnabled = false;
	let typeButtonEnabled = false;

	let crosshairX = 32368;
	let crosshairY = 32198;

	let allAreasData = [];
	let markersData = [];
	let hoveredSubareaId = null;
	let hoveredMarker = null;

	// Animation target variables.
	let panTargetX = null;
	let panTargetY = null;
	let zoomTargetScale = ZOOM_SCALES[zoomLevel];
	let zoomCurrentScale = ZOOM_SCALES[zoomLevel];
	let zoomPivotGameX = null;
	let zoomPivotGameY = null;
	let zoomPivotScreenX = null;
	let zoomPivotScreenY = null;

	// Canvas and cache.
	let canvas, ctx;
	const tileCache = new Map();
	const markerIconCache = new Map();
	const helperCanvas = document.createElement('canvas');
	helperCanvas.width = 256;
	helperCanvas.height = 256;
	const helperContext = helperCanvas.getContext('2d', {
		willReadFrequently: true,
	});

	// Coordinates overlays elements.
	let coordsLabelX, coordsLabelY, coordsLabelZ;
	let floorLabel,
		exivaBtn,
		markersBtn,
		areasBtn,
		typeBtn,
		fullscreenBtn,
		gridBtn;

	const unembed = function (url) {
		return url.replace('/embed', '').replace('?forceBlankTarget', '');
	};

	const setUrlPosition = function (coords, forceHash) {
		const url =
			'#' + coords.x + ',' + coords.y + ',' + coords.floor + ':' + coords.zoom;
		if (forceHash && location.hash != url) {
			window.history.pushState(null, null, url);
		}
		if (isEmbed && fullscreenBtn) {
			fullscreenBtn.href = unembed(location.href);
		}
	};

	const getUrlPosition = function () {
		const position = {
			x: 32368,
			y: 32198,
			floor: 7,
			zoom: 0,
		};
		let parts;
		let hash = window.location.hash.slice(1);
		if (hash.includes('%20')) {
			// Handle URLs containing copy-pasted markers from the
			// tibia-map-data repository, such as:
			//     #"x": 32838, "y": 32818, "z": 11
			// Such URLs do not specify a zoom level.
			hash = decodeURIComponent(hash);
			parts = hash.replace(/[^0-9,]/g, '').split(',');
			position.x = parseInt(parts[0], 10);
			position.y = parseInt(parts[1], 10);
			position.floor = parseInt(parts[2], 10);
			return position;
		}
		// Otherwise, handle URLs containing the expected format:
		//    #32838,32818,11:2
		// Note that the zoom level (`:2`) is optional.
		parts = hash.split(':');
		if (parts[0]) {
			const tempPos = parts[0].split(',');
			if (tempPos.length == 3) {
				position.x = parseInt(tempPos[0], 10);
				position.y = parseInt(tempPos[1], 10);
				position.floor = parseInt(tempPos[2], 10);
			}
		}
		if (parts[1]) {
			position.zoom = parseInt(parts[1], 10);
		}
		return position;
	};

	const clamp = (val, min, max) => Math.max(min, Math.min(max, val));

	const clampCenter = function (x, y, scale) {
		if (!canvas) return { x: x, y: y };
		const halfW = canvas.width / 2 / scale;
		const halfH = canvas.height / 2 / scale;
		const limitX = 256;
		const limitY = 256;

		let xMin = MAP_BOUNDS.xMin - limitX + halfW;
		let xMax = MAP_BOUNDS.xMax + limitX - halfW;
		let yMin = MAP_BOUNDS.yMin - limitY + halfH;
		let yMax = MAP_BOUNDS.yMax + limitY - halfH;

		if (xMin > xMax) {
			const midX = (MAP_BOUNDS.xMin + MAP_BOUNDS.xMax) / 2;
			xMin = midX;
			xMax = midX;
		}
		if (yMin > yMax) {
			const midY = (MAP_BOUNDS.yMin + MAP_BOUNDS.yMax) / 2;
			yMin = midY;
			yMax = midY;
		}

		return {
			x: clamp(x, xMin, xMax),
			y: clamp(y, yMin, yMax),
		};
	};

	const isEmbed =
		location.pathname.indexOf('/embed') !== -1 ||
		location.pathname.indexOf('/poi') !== -1;

	// Load subareas.
	async function loadAreas() {
		const urlParams = new URLSearchParams(window.location.search);
		const container = document.getElementById('map');
		const dataset = container ? container.dataset : {};

		let url = `${PATH_PREFIX}_json/areas.json`;
		if (IS_LOCALHOST) {
			url += '?t=' + Date.now();
		}

		if (urlParams.get('areasUrl')) {
			url = urlParams.get('areasUrl');
		} else if (dataset.areasUrl) {
			url = dataset.areasUrl;
		}

		try {
			const res = await fetch(url);
			if (res.ok) {
				allAreasData = await res.json();
				draw();
				buildAreaLabels();
			}
		} catch (error) {}
	}

	// Load markers.
	async function loadMarkers() {
		// Possible markers sources.
		// A) https://example.com?markers=<base64-json-str>#32368,32198,7:0
		// B) https://example.com?markersUrl=https://example.com/pack.json#32368,32198,7:0
		// C) <div id="map" data-markers="<json-str>" …>
		// D) <div id="map" data-markers-url="https://example.com/pack.json" …>
		// E) Fallback: https://tibiamaps.github.io/tibia-map-data/markers.json.
		const urlParams = new URLSearchParams(window.location.search);

		// 1. Check custom markers inline data in URL params.
		try {
			if (urlParams.get('markers')) {
				markersData = JSON.parse(atob(urlParams.get('markers')));
				draw();
				return;
			}
		} catch (error) {
			console.error('Invalid URL markers parameter.');
		}

		// 2. Check inline data from container dataset.
		const container = document.getElementById('map');
		const dataset = container ? container.dataset : {};
		try {
			if (dataset.markers) {
				markersData = JSON.parse(dataset.markers);
				draw();
				return;
			}
		} catch (error) {
			console.error('Invalid inline data-markers attribute.');
		}

		// 3. Determine URL to fetch.
		let url = URL_PREFIX + 'markers.json';
		if (dataset.markerSetsUrl) {
			url =
				'/compendium/markers.json?base=' +
				encodeURIComponent(markerBase) +
				'&set=' +
				encodeURIComponent(markerSet);
		} else if (urlParams.get('markersUrl')) {
			url = urlParams.get('markersUrl');
		} else if (dataset.markersUrl) {
			url = dataset.markersUrl;
		}

		try {
			const res = await fetch(url);
			if (res.ok) {
				markersData = await res.json();
				draw();
				if (refreshMarkerList) refreshMarkerList();
			}
		} catch (error) {}
	}

	// Render area labels as HTML overlays positioned over the canvas.
	const labelsContainer = document.createElement('div');
	labelsContainer.className = 'map-labels-container';

	function buildAreaLabels() {
		labelsContainer.innerHTML = '';
		if (!areasEnabled || currentFloor !== 7) return;

		allAreasData.forEach((subarea) => {
			const labelEl = document.createElement('div');
			labelEl.className = 'map-subarea-label';
			labelEl.innerHTML = '<span>' + subarea.subarea + '</span>';
			labelsContainer.appendChild(labelEl);

			subarea.el = labelEl;

			labelEl.addEventListener('mouseenter', () => {
				document.getElementById('map').classList.add('map-dimmed');
				labelEl.classList.add('active');
				hoveredSubareaId = subarea.id;
				draw();
			});

			labelEl.addEventListener('mouseleave', () => {
				document.getElementById('map').classList.remove('map-dimmed');
				labelEl.classList.remove('active');
				hoveredSubareaId = null;
				draw();
			});
		});
		updateAreaLabelsPosition();
	}

	function updateAreaLabelsPosition() {
		if (!areasEnabled || currentFloor !== 7) {
			labelsContainer.style.display = 'none';
			return;
		}
		labelsContainer.style.display = 'block';

		const scale = zoomCurrentScale;
		const rect = canvas.getBoundingClientRect();
		const halfW = rect.width / 2;
		const halfH = rect.height / 2;

		allAreasData.forEach((subarea) => {
			if (!subarea.el) return;
			const sx = (subarea.center[0] - centerX) * scale + halfW;
			const sy = (subarea.center[1] - centerY) * scale + halfH;

			// Check if inside canvas boundaries.
			if (sx >= 0 && sx <= rect.width && sy >= 0 && sy <= rect.height) {
				subarea.el.style.display = 'block';
				subarea.el.style.left = sx + 'px';
				subarea.el.style.top = sy + 'px';
			} else {
				subarea.el.style.display = 'none';
			}
		});
	}

	// Main draw function.
	function draw() {
		if (!canvas) return;

		const width = canvas.width;
		const height = canvas.height;
		const scale = zoomCurrentScale;

		ctx.fillStyle = '#000000';
		ctx.fillRect(0, 0, width, height);

		// 1. Draw map tiles.
		const minX = centerX - width / 2 / scale;
		const maxX = centerX + width / 2 / scale;
		const minY = centerY - height / 2 / scale;
		const maxY = centerY + height / 2 / scale;

		const startTileX = Math.floor(
			clamp(minX, MAP_BOUNDS.xMin, MAP_BOUNDS.xMax) / 256,
		);
		const endTileX = Math.floor(
			clamp(maxX, MAP_BOUNDS.xMin, MAP_BOUNDS.xMax) / 256,
		);
		const startTileY = Math.floor(
			clamp(minY, MAP_BOUNDS.yMin, MAP_BOUNDS.yMax) / 256,
		);
		const endTileY = Math.floor(
			clamp(maxY, MAP_BOUNDS.yMin, MAP_BOUNDS.yMax) / 256,
		);

		for (let tx = startTileX; tx <= endTileX; tx++) {
			for (let ty = startTileY; ty <= endTileY; ty++) {
				const tileId = tx * 256 + '_' + ty * 256 + '_' + currentFloor;
				if (KNOWN_TILES && !KNOWN_TILES.has(tileId)) continue;

				let img = tileCache.get(tileId);
				if (!img) {
					img = new Image();
					img.crossOrigin = 'anonymous';
					img.onload = () => draw();
					img.src =
						URL_PREFIX +
						'mapper/Minimap_' +
						(isColorMap ? 'Color' : 'WaypointCost') +
						'_' +
						tileId +
						'.png';
					tileCache.set(tileId, img);
				}

				if (img.complete && img.naturalWidth !== 0) {
					const dx = Math.round((tx * 256 - centerX) * scale + width / 2);
					const dy = Math.round((ty * 256 - centerY) * scale + height / 2);
					const dSize = Math.round(256 * scale);
					ctx.drawImage(img, dx, dy, dSize, dSize);
				}
			}
		}

		// 2. Draw boundaries and dimming overlay.
		if (areasEnabled && currentFloor === 7) {
			let hoveredSubarea = null;

			// Viewport bounds in game coordinates.
			const viewMinX = centerX - width / 2 / scale;
			const viewMaxX = centerX + width / 2 / scale;
			const viewMinY = centerY - height / 2 / scale;
			const viewMaxY = centerY + height / 2 / scale;

			allAreasData.forEach((subarea) => {
				if (subarea.id === hoveredSubareaId) {
					hoveredSubarea = subarea;
					return;
				}

				// Viewport culling using bounding box.
				if (
					subarea.bbox[2] < viewMinX ||
					subarea.bbox[0] > viewMaxX ||
					subarea.bbox[3] < viewMinY ||
					subarea.bbox[1] > viewMaxY
				) {
					return;
				}

				// Draw normal yellow stroke outlines.
				ctx.lineWidth = 1.5 * Math.sqrt(scale);
				ctx.strokeStyle = '#ffcc00';
				subarea.rings.forEach((ring) => {
					ctx.beginPath();
					ring.forEach((pt, idx) => {
						const sx = (pt[0] - centerX) * scale + width / 2;
						const sy = (pt[1] - centerY) * scale + height / 2;
						if (idx === 0) ctx.moveTo(sx, sy);
						else ctx.lineTo(sx, sy);
					});
					ctx.closePath();
					ctx.stroke();
				});
			});

			// If a subarea is hovered, draw the dimming overlay with cutouts.
			if (hoveredSubarea) {
				ctx.fillStyle = 'rgba(0, 0, 0, 0.5)';
				ctx.beginPath();
				ctx.rect(0, 0, width, height);

				hoveredSubarea.rings.forEach((ring) => {
					ring.forEach((pt, idx) => {
						const sx = (pt[0] - centerX) * scale + width / 2;
						const sy = (pt[1] - centerY) * scale + height / 2;
						if (idx === 0) ctx.moveTo(sx, sy);
						else ctx.lineTo(sx, sy);
					});
				});
				ctx.closePath();
				ctx.fill('evenodd');

				// Draw the hovered subarea's outlines thicker.
				ctx.lineWidth = 3.0 * Math.sqrt(scale);
				ctx.strokeStyle = '#ffcc00';
				hoveredSubarea.rings.forEach((ring) => {
					ctx.beginPath();
					ring.forEach((pt, idx) => {
						const sx = (pt[0] - centerX) * scale + width / 2;
						const sy = (pt[1] - centerY) * scale + height / 2;
						if (idx === 0) ctx.moveTo(sx, sy);
						else ctx.lineTo(sx, sy);
					});
					ctx.closePath();
					ctx.stroke();
				});
			}
		}

		// 2.5 Draw grid overlay.
		if (gridEnabled) {
			ctx.strokeStyle = 'rgba(255, 255, 255, 0.4)';
			ctx.lineWidth = 1;
			ctx.beginPath();

			const sxMin = Math.round((MAP_BOUNDS.xMin - centerX) * scale + width / 2);
			const sxMax = Math.round((MAP_BOUNDS.xMax - centerX) * scale + width / 2);
			const syMin = Math.round(
				(MAP_BOUNDS.yMin - centerY) * scale + height / 2,
			);
			const syMax = Math.round(
				(MAP_BOUNDS.yMax - centerY) * scale + height / 2,
			);

			// Draw vertical grid lines.
			for (let gx = startTileX * 256; gx <= (endTileX + 1) * 256; gx += 256) {
				if (gx < MAP_BOUNDS.xMin || gx > MAP_BOUNDS.xMax) continue;
				const sx = Math.round((gx - centerX) * scale + width / 2);
				ctx.moveTo(sx, Math.max(0, syMin));
				ctx.lineTo(sx, Math.min(height, syMax));
			}

			// Draw horizontal grid lines.
			for (let gy = startTileY * 256; gy <= (endTileY + 1) * 256; gy += 256) {
				if (gy < MAP_BOUNDS.yMin || gy > MAP_BOUNDS.yMax) continue;
				const sy = Math.round((gy - centerY) * scale + height / 2);
				ctx.moveTo(Math.max(0, sxMin), sy);
				ctx.lineTo(Math.min(width, sxMax), sy);
			}

			ctx.stroke();
		}

		// 3. Draw exiva crosshairs.
		// 3a. Draw target 1x1 square (always visible).
		const tx = Math.round((crosshairX - centerX) * scale + width / 2);
		const ty = Math.round((crosshairY - centerY) * scale + height / 2);
		const tSize = Math.round(Math.max(1, scale));
		ctx.strokeRect(tx, ty, tSize, tSize);

		// 3b. Center crosshair lines exactly on the target square.
		const cx = Math.round(tx + tSize / 2);
		const cy = Math.round(ty + tSize / 2);
		ctx.strokeStyle = '#333333';
		ctx.lineWidth = 2;
		if (exivaEnabled) {
			// 3b. Draw exiva 99 & 250 concentric squares.
			const s99 = Math.round(99 * scale);
			ctx.strokeRect(tx - s99, ty - s99, tSize + s99 * 2, tSize + s99 * 2);

			const s250 = Math.round(250 * scale);
			ctx.strokeRect(tx - s250, ty - s250, tSize + s250 * 2, tSize + s250 * 2);

			// 3c. Draw 8 radar guideline angles.
			const R = 3000;
			const angles = [22.5, 67.5, 112.5, 157.5, 202.5, 247.5, 292.5, 337.5];
			ctx.beginPath();
			angles.forEach((deg) => {
				const rad = (deg * Math.PI) / 180;
				ctx.moveTo(cx, cy);
				ctx.lineTo(cx + R * Math.cos(rad), cy + R * Math.sin(rad));
			});
			ctx.stroke();
		} else {
			// 3d. Draw horizontal and vertical crosshair lines.
			ctx.beginPath();
			ctx.moveTo(cx, 0);
			ctx.lineTo(cx, height);
			ctx.moveTo(0, cy);
			ctx.lineTo(width, cy);
			ctx.stroke();
		}

		// 4. Draw markers.
		if (markersEnabled) {
			markersData.forEach((m) => {
				if (m.z !== currentFloor) return;
				const mx = Math.round((m.x + 0.5 - centerX) * scale + width / 2);
				const my = Math.round((m.y + 0.5 - centerY) * scale + height / 2);

				const iconName = m.icon
					.replace('!', 'exclamation')
					.replace('$', 'dollar')
					.replace('?', 'question')
					.replace(' ', '-');
				const iconUrl = IMAGE_URL_PREFIX + iconName + '.png';

				let iconImg = markerIconCache.get(iconUrl);
				if (!iconImg) {
					iconImg = new Image();
					iconImg.onload = () => draw();
					iconImg.src = iconUrl;
					markerIconCache.set(iconUrl, iconImg);
				}

				if (iconImg.complete && iconImg.naturalWidth !== 0) {
					ctx.drawImage(
						iconImg,
						Math.round(mx - 5.5),
						Math.round(my - 5.5),
						11,
						11,
					);
				}
			});
		}

		drawRespawns();

		// Update UI overlays positions.
		updateAreaLabelsPosition();
	}

	const RESPAWN_CELL_PIXELS = 30;
	let respawnCreature = null;
	let respawnClusters = [];
	let respawnClustersKey = '';

	function updateRespawnClusters() {
		const scale = ZOOM_SCALES[zoomLevel];
		const key = `${respawnCreature.name}|${currentFloor}|${scale}`;
		if (key === respawnClustersKey) return;
		respawnClustersKey = key;
		const cell = RESPAWN_CELL_PIXELS / scale;
		const cells = new Map();
		respawnCreature.points.forEach(([x, y, z]) => {
			const id = `${Math.floor(x / cell)},${Math.floor(y / cell)},${z}`;
			const c = cells.get(id) || { x: 0, y: 0, z, count: 0 };
			c.x += x + 0.5;
			c.y += y + 0.5;
			c.count++;
			cells.set(id, c);
		});
		respawnClusters = [...cells.values()]
			.map((c) => ({ ...c, x: c.x / c.count, y: c.y / c.count }))
			.sort((a, b) => (a.z === currentFloor) - (b.z === currentFloor) || a.y - b.y);
	}

	function drawRespawns() {
		if (!respawnCreature) return;
		updateRespawnClusters();
		const { icon } = respawnCreature;
		const ready = icon && icon.complete && icon.naturalWidth !== 0;
		ctx.save();
		ctx.font = 'bold 14px sans-serif';
		ctx.textBaseline = 'middle';
		ctx.lineJoin = 'round';
		const counts = [];
		respawnClusters.forEach((c) => {
			const sx = Math.round((c.x - centerX) * zoomCurrentScale + canvas.width / 2);
			const sy = Math.round((c.y - centerY) * zoomCurrentScale + canvas.height / 2);
			if (sx < -40 || sy < -40 || sx > canvas.width + 40 || sy > canvas.height + 40) {
				return;
			}
			const here = c.z === currentFloor;
			ctx.globalAlpha = here ? 1 : 0.45;
			const box = here ? 34 : 18;
			let half = here ? 6 : 4;
			if (ready) {
				const ratio = Math.min(1, box / Math.max(icon.naturalWidth, icon.naturalHeight));
				const w = Math.round(icon.naturalWidth * ratio);
				const h = Math.round(icon.naturalHeight * ratio);
				ctx.drawImage(icon, Math.round(sx - w / 2), Math.round(sy - h / 2), w, h);
				half = w / 2;
			} else {
				ctx.beginPath();
				ctx.arc(sx, sy, half, 0, 2 * Math.PI);
				ctx.fillStyle = '#e53935';
				ctx.fill();
			}
			if (here && c.count > 1) counts.push([c.count + 'x', sx + half - 4, sy + 8]);
		});
		ctx.globalAlpha = 1;
		ctx.lineWidth = 3;
		ctx.strokeStyle = '#000';
		ctx.fillStyle = '#fff';
		counts.forEach(([text, x, y]) => {
			ctx.strokeText(text, x, y);
			ctx.fillText(text, x, y);
		});
		ctx.restore();
	}

	function findRespawnAt(mouseX, mouseY) {
		if (!respawnCreature) return null;
		for (let i = respawnClusters.length - 1; i >= 0; i--) {
			const c = respawnClusters[i];
			const dx = (c.x - centerX) * zoomCurrentScale + canvas.width / 2 - mouseX;
			const dy = (c.y - centerY) * zoomCurrentScale + canvas.height / 2 - mouseY;
			const reach = c.z === currentFloor ? 16 : 9;
			if (Math.abs(dx) <= reach && Math.abs(dy) <= reach) return c;
		}
		return null;
	}

	function showRespawns(creature) {
		respawnCreature = creature;
		respawnClusters = [];
		respawnClustersKey = '';
		if (creature && creature.icon) creature.icon.onload = () => draw();
		draw();
	}

	// Tooltip element for markers.
	const tooltipEl = document.createElement('div');
	tooltipEl.className = 'map-marker-tooltip';

	function checkHover(event) {
		if (!canvas) return;
		const rect = canvas.getBoundingClientRect();
		const mouseX = event.clientX - rect.left;
		const mouseY = event.clientY - rect.top;
		const scale = zoomCurrentScale;

		// Convert screen mouse coordinates back to game coordinates.
		const gameX = (mouseX - rect.width / 2) / scale + centerX;
		const gameY = (mouseY - rect.height / 2) / scale + centerY;

		// 1. Update coords display HUD.
		coordsLabelX.textContent = 'X: ' + Math.floor(gameX);
		coordsLabelY.textContent = 'Y: ' + Math.floor(gameY);

		// 2. Check marker hover.
		let foundMarker = null;
		if (markersEnabled) {
			for (let i = 0; i < markersData.length; i++) {
				const m = markersData[i];
				if (m.z !== currentFloor) continue;
				const dist =
					Math.sqrt(
						Math.pow(m.x + 0.5 - gameX, 2) + Math.pow(m.y + 0.5 - gameY, 2),
					) * scale;
				if (dist <= 7.0) {
					// Hover hit zone within 7px radius.
					foundMarker = m;
					break;
				}
			}
		}

		if (
			foundMarker &&
			foundMarker.description &&
			foundMarker.description.trim()
		) {
			hoveredMarker = foundMarker;
			tooltipEl.textContent = foundMarker.description;
			tooltipEl.style.display = 'block';
			tooltipEl.style.left = mouseX + 10 + 'px';
			tooltipEl.style.top = mouseY + 10 + 'px';
		} else {
			hoveredMarker = null;
			const respawn = findRespawnAt(mouseX, mouseY);
			if (respawn) {
				tooltipEl.textContent =
					`${respawn.count}x ${respawnCreature.name}` +
					(respawn.z === currentFloor ? '' : ` (floor ${formatFloor(respawn.z)})`);
				tooltipEl.style.display = 'block';
				tooltipEl.style.left = mouseX + 10 + 'px';
				tooltipEl.style.top = mouseY + 10 + 'px';
			} else {
				tooltipEl.style.display = 'none';
			}
		}
	}

	// Floor selection.
	function setFloor(newFloor) {
		if (newFloor < 0 || newFloor > 15) return;
		currentFloor = newFloor;
		floorLabel.textContent = formatFloor(currentFloor);
		coordsLabelZ.textContent = 'Z: ' + currentFloor;
		tileCache.clear();
		draw();
		buildAreaLabels();
		setUrlPosition(
			{ x: crosshairX, y: crosshairY, floor: currentFloor, zoom: zoomLevel },
			true,
		);
		if (refreshMarkerEditor) refreshMarkerEditor();
	}

	const formatFloor = function (floor) {
		if (floor === 7) {
			return '0';
		}
		if (floor < 7) {
			return '+' + (7 - floor);
		}
		return '-' + (floor - 7);
	};

	// Zoom operations.
	function zoomTo(newZoom, pivotX, pivotY) {
		newZoom = clamp(newZoom, 0, 4);
		if (newZoom === zoomLevel) return;

		const oldScale = zoomCurrentScale;
		zoomLevel = newZoom;
		zoomTargetScale = ZOOM_SCALES[zoomLevel];

		if (pivotX !== undefined && pivotY !== undefined) {
			// Record the pivot point in game coordinates using the current scale.
			zoomPivotGameX = (pivotX - canvas.width / 2) / oldScale + centerX;
			zoomPivotGameY = (pivotY - canvas.height / 2) / oldScale + centerY;
			zoomPivotScreenX = pivotX;
			zoomPivotScreenY = pivotY;
		} else {
			// Center of canvas as fallback pivot.
			zoomPivotGameX = centerX;
			zoomPivotGameY = centerY;
			zoomPivotScreenX = canvas.width / 2;
			zoomPivotScreenY = canvas.height / 2;
		}

		setUrlPosition(
			{ x: crosshairX, y: crosshairY, floor: currentFloor, zoom: zoomLevel },
			true,
		);
	}

	// Toggle operations.
	function toggleExiva() {
		exivaEnabled = !exivaEnabled;
		exivaBtn.classList.toggle('active', exivaEnabled);
		draw();
	}

	// Toggle markers.
	function toggleMarkers() {
		markersEnabled = !markersEnabled;
		markersBtn.classList.toggle('active', markersEnabled);
		draw();
	}

	// Toggle areas.
	function toggleAreas() {
		areasEnabled = !areasEnabled;
		areasBtn.classList.toggle('active', areasEnabled);
		draw();
		buildAreaLabels();
	}

	// Toggle grid.
	function toggleGrid() {
		gridEnabled = !gridEnabled;
		gridBtn.classList.toggle('active', gridEnabled);
		draw();
	}

	// Toggle map type.
	function toggleMapType() {
		isColorMap = !isColorMap;
		typeBtn.classList.toggle('active', !isColorMap);
		tileCache.clear();
		draw();
	}

	// Log friction value for a tile in pathfinding mode.
	const logTileFriction = (tileId, pixelX, pixelY) => {
		let img = tileCache.get(tileId);
		if (!img) {
			img = new Image();
			img.crossOrigin = 'anonymous';
			img.onload = () => draw();
			img.src = `${URL_PREFIX}mapper/Minimap_WaypointCost_${tileId}.png`;
			tileCache.set(tileId, img);
		}
		const process = () => {
			if (img.naturalWidth === 0) return;
			if (!img._imageData) {
				helperContext.clearRect(0, 0, 256, 256);
				helperContext.drawImage(img, 0, 0);
				img._imageData = helperContext.getImageData(0, 0, 256, 256).data;
			}
			const offset = (pixelY * 256 + pixelX) * 4;
			const r = img._imageData[offset];
			const g = img._imageData[offset + 1];
			const b = img._imageData[offset + 2];
			if (r === 0xff && g === 0x00 && b === 0xff) {
				console.log('#FF00FF unexplored');
			} else if (r === 0xff && g === 0xff && b === 0x00) {
				console.log('#FFFF00 unwalkable');
			} else {
				console.assert(r === g && g === b);
				console.log(`friction=${r}`);
			}
		};
		if (img.complete && img.naturalWidth !== 0) {
			process();
		} else {
			img.addEventListener('load', process, { once: true });
		}
	};

	// Toggle pseudo fullscreen.
	function togglePseudoFullscreen() {
		pseudoFullscreenEnabled = !pseudoFullscreenEnabled;
		document.documentElement.classList.toggle(
			'map-pseudo-fullscreen',
			pseudoFullscreenEnabled,
		);
		fullscreenBtn.classList.toggle('active', pseudoFullscreenEnabled);
		resizeCanvas();
	}

	// LERP animation loop.
	function updateAnimation() {
		let needsRedraw = false;

		// 1. Pan smoothing interpolation.
		if (panTargetX !== null && panTargetY !== null) {
			const nextX = centerX + (panTargetX - centerX) * 0.25;
			const nextY = centerY + (panTargetY - centerY) * 0.25;
			const clamped = clampCenter(nextX, nextY, zoomCurrentScale);
			centerX = clamped.x;
			centerY = clamped.y;

			if (
				Math.abs(centerX - panTargetX) < 0.05 &&
				Math.abs(centerY - panTargetY) < 0.05
			) {
				centerX = panTargetX;
				centerY = panTargetY;
				panTargetX = null;
				panTargetY = null;
			}
			needsRedraw = true;
		}

		// 2. Zoom smoothing interpolation.
		if (Math.abs(zoomCurrentScale - zoomTargetScale) > 0.01) {
			zoomCurrentScale += (zoomTargetScale - zoomCurrentScale) * 0.2;
			if (zoomPivotGameX !== null && zoomPivotGameY !== null) {
				const tx =
					zoomPivotGameX -
					(zoomPivotScreenX - canvas.width / 2) / zoomCurrentScale;
				const ty =
					zoomPivotGameY -
					(zoomPivotScreenY - canvas.height / 2) / zoomCurrentScale;
				const clamped = clampCenter(tx, ty, zoomCurrentScale);
				centerX = clamped.x;
				centerY = clamped.y;
			}
			needsRedraw = true;
		} else {
			if (zoomCurrentScale !== zoomTargetScale) {
				zoomCurrentScale = zoomTargetScale;
				needsRedraw = true;
			}
			if (zoomPivotGameX !== null) {
				const tx =
					zoomPivotGameX -
					(zoomPivotScreenX - canvas.width / 2) / zoomCurrentScale;
				const ty =
					zoomPivotGameY -
					(zoomPivotScreenY - canvas.height / 2) / zoomCurrentScale;
				const clamped = clampCenter(tx, ty, zoomCurrentScale);
				centerX = clamped.x;
				centerY = clamped.y;
				zoomPivotGameX = null;
				zoomPivotGameY = null;
				needsRedraw = true;
			}
		}

		if (needsRedraw) {
			draw();
		}
		requestAnimationFrame(updateAnimation);
	}
	requestAnimationFrame(updateAnimation);

	// Resize canvas to container.
	function resizeCanvas() {
		if (!canvas) return;
		const container = document.getElementById('map');
		canvas.width = container.clientWidth;
		canvas.height = container.clientHeight;
		ctx.imageSmoothingEnabled = false;

		const clamped = clampCenter(centerX, centerY, zoomCurrentScale);
		centerX = clamped.x;
		centerY = clamped.y;

		draw();
	}

	// Initialize custom map viewer.
	function initMap() {
		const container = document.getElementById('map');

		// 1. Parse initial dataset state.
		const dataset = container ? container.dataset : {};
		if (dataset.markersEnabled !== undefined) {
			markersEnabled = dataset.markersEnabled === 'true';
		}
		if (dataset.areasEnabled !== undefined) {
			areasEnabled = dataset.areasEnabled === 'true';
		}
		if (dataset.exivaEnabled !== undefined) {
			exivaEnabled = dataset.exivaEnabled === 'true';
		}
		if (dataset.typeButtonEnabled !== undefined) {
			typeButtonEnabled = dataset.typeButtonEnabled === 'true';
		}
		if (dataset.gridEnabled !== undefined) {
			gridEnabled = dataset.gridEnabled === 'true';
		}

		const initial = getUrlPosition();
		centerX = initial.x;
		centerY = initial.y;
		currentFloor = initial.floor;
		zoomLevel = initial.zoom;

		crosshairX = centerX;
		crosshairY = centerY;

		zoomTargetScale = ZOOM_SCALES[zoomLevel];
		zoomCurrentScale = ZOOM_SCALES[zoomLevel];

		// 2. Build canvas.
		canvas = document.createElement('canvas');
		canvas.style.display = 'block';
		canvas.style.imageRendering = 'pixelated';
		container.innerHTML = '';
		container.appendChild(canvas);
		container.appendChild(labelsContainer);
		container.appendChild(tooltipEl);
		ctx = canvas.getContext('2d');
		ctx.imageSmoothingEnabled = false;

		// 3. Register canvas listeners.
		let isDragging = false;
		let hasDragged = false;
		let dragStartX, dragStartY;
		let dragStartCenterX, dragStartCenterY;

		canvas.addEventListener('mousedown', (event) => {
			if (event.button !== 0) return;
			isDragging = true;
			hasDragged = false;
			dragStartX = event.clientX;
			dragStartY = event.clientY;
			dragStartCenterX = centerX;
			dragStartCenterY = centerY;
			panTargetX = null; // Interrupt keyboard animations.
			panTargetY = null;
		});

		window.addEventListener('mouseup', () => {
			isDragging = false;
		});

		canvas.addEventListener('mousemove', (event) => {
			if (isDragging) {
				if ((event.buttons & 1) === 0) {
					isDragging = false;
					checkHover(event);
					return;
				}
				const dx = event.clientX - dragStartX;
				const dy = event.clientY - dragStartY;
				if (
					Math.abs(dx) > DRAG_THRESHOLD_PIXELS ||
					Math.abs(dy) > DRAG_THRESHOLD_PIXELS
				) {
					hasDragged = true;
				}
				const scale = zoomCurrentScale;
				const tx = dragStartCenterX - dx / scale;
				const ty = dragStartCenterY - dy / scale;
				const clamped = clampCenter(tx, ty, scale);
				centerX = clamped.x;
				centerY = clamped.y;
				draw();
			} else {
				checkHover(event);
			}
		});

		// Mouse wheel instant snapping zoom with cooldown.
		let lastZoomTime = 0;
		const cooldownMs = 150;
		container.addEventListener('wheel', (event) => {
			event.preventDefault();
			const now = Date.now();
			if (now - lastZoomTime < cooldownMs) return;
			lastZoomTime = now;

			const rect = canvas.getBoundingClientRect();
			const pivotX = event.clientX - rect.left;
			const pivotY = event.clientY - rect.top;

			const newZoom = event.deltaY < 0 ? zoomLevel + 1 : zoomLevel - 1;
			zoomTo(newZoom, pivotX, pivotY);
		});

		// Canvas click updates exiva crosshairs and hash.
		canvas.addEventListener('click', (event) => {
			if (hasDragged) return;
			const rect = canvas.getBoundingClientRect();
			const mouseX = event.clientX - rect.left;
			const mouseY = event.clientY - rect.top;
			const scale = zoomCurrentScale;

			crosshairX = Math.floor((mouseX - rect.width / 2) / scale + centerX);
			crosshairY = Math.floor((mouseY - rect.height / 2) / scale + centerY);

			setUrlPosition(
				{ x: crosshairX, y: crosshairY, floor: currentFloor, zoom: zoomLevel },
				true,
			);

			if (window.console) {
				const xID = Math.floor(crosshairX / 256) * 256;
				const yID = Math.floor(crosshairY / 256) * 256;
				const id = xID + '_' + yID + '_' + currentFloor;
				console.log(id);

				if (!isColorMap) {
					const pixelX = crosshairX - xID;
					const pixelY = crosshairY - yID;
					logTileFriction(id, pixelX, pixelY);
				}
			}

			draw();
		});

		// Touch drag support.
		canvas.addEventListener('touchstart', (event) => {
			if (event.touches.length !== 1) return;
			isDragging = true;
			hasDragged = false;
			dragStartX = event.touches[0].clientX;
			dragStartY = event.touches[0].clientY;
			dragStartCenterX = centerX;
			dragStartCenterY = centerY;
			panTargetX = null;
			panTargetY = null;
		});

		canvas.addEventListener('touchmove', (event) => {
			if (!isDragging || event.touches.length !== 1) return;
			const dx = event.touches[0].clientX - dragStartX;
			const dy = event.touches[0].clientY - dragStartY;
			if (
				Math.abs(dx) > DRAG_THRESHOLD_PIXELS ||
				Math.abs(dy) > DRAG_THRESHOLD_PIXELS
			) {
				hasDragged = true;
			}
			const scale = zoomCurrentScale;
			const tx = dragStartCenterX - dx / scale;
			const ty = dragStartCenterY - dy / scale;
			const clamped = clampCenter(tx, ty, scale);
			centerX = clamped.x;
			centerY = clamped.y;
			draw();
		});

		canvas.addEventListener('touchend', () => {
			isDragging = false;
		});
		canvas.addEventListener('touchcancel', () => {
			isDragging = false;
		});

		window.addEventListener('blur', () => {
			isDragging = false;
		});

		window.addEventListener('resize', () => {
			isDragging = false;
			resizeCanvas();
		});
		resizeCanvas();

		// Load external assets.
		loadAreas();
		loadMarkers();

		// 4. Build HUD overlays.
		buildHUD();
	}

	// Build HTML HUD panels.
	function buildHUD() {
		const container = document.getElementById('map');
		const controlsContainer = document.createElement('div');
		controlsContainer.className = 'map-controls';
		container.appendChild(controlsContainer);

		// Floor changer group.
		const floorGroup = document.createElement('div');
		floorGroup.className = 'map-control-group';
		controlsContainer.appendChild(floorGroup);

		const upBtn = document.createElement('button');
		upBtn.className = 'map-btn';
		upBtn.textContent = '▲';
		upBtn.title = 'Go up one floor (K)';
		upBtn.addEventListener('click', () => setFloor(currentFloor - 1));
		floorGroup.appendChild(upBtn);

		floorLabel = document.createElement('span');
		floorLabel.className = 'map-floor-display';
		floorLabel.textContent = formatFloor(currentFloor);
		floorGroup.appendChild(floorLabel);

		const downBtn = document.createElement('button');
		downBtn.className = 'map-btn';
		downBtn.textContent = '▼';
		downBtn.title = 'Go down one floor (J)';
		downBtn.addEventListener('click', () => setFloor(currentFloor + 1));
		floorGroup.appendChild(downBtn);

		// Overlay toggles group.
		const toggleGroup = document.createElement('div');
		toggleGroup.className = 'map-control-group';
		controlsContainer.appendChild(toggleGroup);

		exivaBtn = document.createElement('button');
		exivaBtn.className = 'map-btn';
		exivaBtn.textContent = 'E';
		exivaBtn.title = 'Toggle exiva overlay (E)';
		if (exivaEnabled) exivaBtn.classList.add('active');
		exivaBtn.addEventListener('click', toggleExiva);
		toggleGroup.appendChild(exivaBtn);

		markersBtn = document.createElement('button');
		markersBtn.className = 'map-btn';
		markersBtn.textContent = 'M';
		markersBtn.title = 'Toggle markers (M)';
		if (markersEnabled) markersBtn.classList.add('active');
		markersBtn.addEventListener('click', toggleMarkers);
		toggleGroup.appendChild(markersBtn);

		areasBtn = document.createElement('button');
		areasBtn.className = 'map-btn';
		areasBtn.textContent = 'A';
		areasBtn.title = 'Toggle subarea outlines (A)';
		if (areasEnabled) areasBtn.classList.add('active');
		areasBtn.addEventListener('click', toggleAreas);
		toggleGroup.appendChild(areasBtn);

		typeBtn = document.createElement('button');
		typeBtn.className = 'map-btn';
		typeBtn.textContent = 'P';
		typeBtn.title = 'Toggle map type (P)';
		typeBtn.addEventListener('click', toggleMapType);
		if (!typeButtonEnabled) {
			typeBtn.style.display = 'none';
		}
		toggleGroup.appendChild(typeBtn);

		gridBtn = document.createElement('button');
		gridBtn.className = 'map-btn';
		gridBtn.textContent = 'G';
		gridBtn.title = 'Toggle grid overlay (G)';
		gridBtn.style.display = 'none';
		if (gridEnabled) gridBtn.classList.add('active');
		gridBtn.addEventListener('click', toggleGrid);
		toggleGroup.appendChild(gridBtn);

		// Fullscreen group.
		const fsGroup = document.createElement('div');
		fsGroup.className = 'map-control-group';
		controlsContainer.appendChild(fsGroup);

		if (isEmbed) {
			fullscreenBtn = document.createElement('a');
			fullscreenBtn.className = 'map-btn';
			fullscreenBtn.textContent = 'F';
			fullscreenBtn.title = 'Toggle pseudo-fullscreen (F)';
			fullscreenBtn.href = unembed(location.href);
			const forceBlankTarget = new URLSearchParams(location.search).has(
				'forceBlankTarget',
			);
			if (forceBlankTarget) {
				fullscreenBtn.target = '_blank';
			}
			fullscreenBtn.addEventListener('click', function (event) {
				if (forceBlankTarget) {
					window.open(fullscreenBtn.href, '_blank');
				} else {
					window.top.location = fullscreenBtn.href;
				}
				event.preventDefault();
			});
		} else {
			fullscreenBtn = document.createElement('button');
			fullscreenBtn.className = 'map-btn';
			fullscreenBtn.textContent = 'F';
			fullscreenBtn.title = 'Toggle pseudo-fullscreen (F)';
			fullscreenBtn.addEventListener('click', togglePseudoFullscreen);
		}
		fsGroup.appendChild(fullscreenBtn);

		const editorUrl = container.dataset.markerEditorUrl;
		if (editorUrl) {
			buildMarkerEditor(container, controlsContainer, editorUrl);
		}
		if (container.dataset.markerSetsUrl) {
			buildSetsToolbar(container, container.dataset.markerSetsUrl);
		}
		if (container.dataset.respawnsUrl) {
			buildTierPanel(container, container.dataset.respawnsUrl);
		}

		// Coordinates labels.
		const coordsOverlay = document.createElement('div');
		coordsOverlay.className = 'coords-overlay';
		container.appendChild(coordsOverlay);

		coordsLabelX = document.createElement('span');
		coordsLabelX.id = 'coords-x';
		coordsLabelX.textContent = 'X: ' + Math.floor(centerX);
		coordsOverlay.appendChild(coordsLabelX);

		coordsLabelY = document.createElement('span');
		coordsLabelY.id = 'coords-y';
		coordsLabelY.textContent = 'Y: ' + Math.floor(centerY);
		coordsOverlay.appendChild(coordsLabelY);

		coordsLabelZ = document.createElement('span');
		coordsLabelZ.id = 'coords-z';
		coordsLabelZ.textContent = 'Z: ' + currentFloor;
		coordsOverlay.appendChild(coordsLabelZ);
	}

	const MARKER_ICONS = [
		'!', '?', '$', 'bag', 'checkmark', 'cross', 'crossmark', 'down', 'flag',
		'lock', 'mouth', 'skull', 'spear', 'star', 'sword', 'up',
		'red up', 'red down', 'red left', 'red right',
	];
	const iconFile = (icon) =>
		IMAGE_URL_PREFIX +
		icon
			.replace('!', 'exclamation')
			.replace('$', 'dollar')
			.replace('?', 'question')
			.replace(' ', '-') +
		'.png';
	const storage = (() => {
		try {
			return window.localStorage;
		} catch (error) {
			return null;
		}
	})();
	let markerBase = 'markers';
	let markerSet = '';
	const currentMapKey = () =>
		markerSet ? 'set:' + markerSet : 'base:' + markerBase;
	const isOwnMap = () => Boolean(markerSet);
	const setMap = (key) => {
		if (key.startsWith('set:')) {
			markerBase = 'none';
			markerSet = key.slice(4);
		} else {
			markerBase = key.slice(5) || 'markers';
			markerSet = '';
		}
		if (storage) storage.setItem('compendium.map', currentMapKey());
	};
	setMap((storage && storage.getItem('compendium.map')) || 'base:markers');
	const setQuery = () => '?set=' + encodeURIComponent(markerSet);
	const TIBIA_ICON_URL = `${PATH_PREFIX}_img/tibia-client.png`;
	let openMarkerEditor = null;
	let refreshMarkerList = null;

	function goToPosition(x, y, z) {
		crosshairX = x;
		crosshairY = y;
		centerX = x + 0.5;
		centerY = y + 0.5;
		panTargetX = null;
		panTargetY = null;
		if (zoomLevel < 2) zoomTo(2);
		if (z !== currentFloor) {
			setFloor(z);
		} else {
			setUrlPosition({ x, y, floor: z, zoom: zoomLevel }, true);
			draw();
		}
		if (refreshMarkerEditor) refreshMarkerEditor();
	}
	let refreshMarkerEditor = null;

	function buildMarkerEditor(container, controlsContainer, editorUrl) {
		const group = document.createElement('div');
		group.className = 'map-control-group';
		controlsContainer.appendChild(group);

		const addBtn = document.createElement('button');
		addBtn.className = 'map-btn';
		addBtn.textContent = '+';
		addBtn.title = 'Create a marker at the crosshair sqm (N)';
		group.appendChild(addBtn);

		const panel = document.createElement('div');
		panel.className = 'marker-editor';
		panel.hidden = true;
		container.appendChild(panel);
		panel.addEventListener('keydown', (event) => event.stopPropagation());

		const title = document.createElement('div');
		title.className = 'marker-editor-title';
		panel.appendChild(title);

		const hint = document.createElement('div');
		hint.className = 'marker-editor-hint';
		hint.textContent = 'Click the map to change the sqm.';
		panel.appendChild(hint);

		let selectedIcon = 'flag';
		const grid = document.createElement('div');
		grid.className = 'marker-editor-icons';
		panel.appendChild(grid);
		const iconButtons = MARKER_ICONS.map((icon) => {
			const b = document.createElement('button');
			b.type = 'button';
			b.title = icon;
			b.dataset.icon = icon;
			const img = document.createElement('img');
			img.src = iconFile(icon);
			img.alt = icon;
			b.appendChild(img);
			b.addEventListener('click', () => selectIcon(icon));
			grid.appendChild(b);
			return b;
		});
		const selectIcon = (icon) => {
			selectedIcon = icon;
			iconButtons.forEach((b) =>
				b.classList.toggle('selected', b.dataset.icon === icon),
			);
		};
		selectIcon(selectedIcon);

		const input = document.createElement('input');
		input.type = 'text';
		input.placeholder = 'Description';
		input.className = 'marker-editor-input';
		panel.appendChild(input);

		const existing = document.createElement('div');
		existing.className = 'marker-editor-existing';
		panel.appendChild(existing);

		const status = document.createElement('div');
		status.className = 'marker-editor-status';
		panel.appendChild(status);

		const actions = document.createElement('div');
		actions.className = 'marker-editor-actions';
		panel.appendChild(actions);
		const saveBtn = document.createElement('button');
		saveBtn.type = 'button';
		saveBtn.textContent = 'Save';
		saveBtn.className = 'primary';
		actions.appendChild(saveBtn);
		const cancelBtn = document.createElement('button');
		cancelBtn.type = 'button';
		cancelBtn.textContent = 'Close';
		actions.appendChild(cancelBtn);

		let pos = null;
		const markersHere = () =>
			markersData.filter(
				(m) => m.x === pos.x && m.y === pos.y && m.z === pos.z,
			);

		const refresh = () => {
			pos = { x: crosshairX, y: crosshairY, z: currentFloor };
			title.textContent = isOwnMap()
				? `New marker at ${pos.x},${pos.y},${pos.z} (map ${markerSet})`
				: `Sqm ${pos.x},${pos.y},${pos.z}: open one of your maps to add markers`;
			existing.textContent = '';
			markersHere().forEach((m) => {
				const row = document.createElement('div');
				row.className = 'marker-editor-row';
				const img = document.createElement('img');
				img.src = iconFile(m.icon);
				row.appendChild(img);
				const text = document.createElement('span');
				text.textContent = m.description || '(no description)';
				row.appendChild(text);
				if (m.source) {
					const del = document.createElement('button');
					del.type = 'button';
					del.textContent = 'Delete';
					del.addEventListener('click', () => remove(m));
					row.appendChild(del);
				} else {
					const tag = document.createElement('em');
					tag.textContent = 'official';
					row.appendChild(tag);
				}
				existing.appendChild(row);
			});
		};

		const send = async (path, body, done) => {
			status.textContent = 'Saving…';
			try {
				const res = await fetch(editorUrl + path + setQuery(), {
					method: 'POST',
					headers: { 'Content-Type': 'application/json' },
					body: JSON.stringify(body),
				});
				const data = await res.json().catch(() => ({}));
				if (!res.ok) throw new Error(data.error || res.status);
				await loadMarkers();
				refresh();
				status.textContent = done;
				return true;
			} catch (error) {
				status.textContent = 'Error: ' + error.message;
				return false;
			}
		};

		const save = async () => {
			if (!isOwnMap()) {
				status.textContent =
					'This is a TibiaMaps map. Create (New) or open one of your maps to add markers.';
				return;
			}
			const description = input.value.trim();
			if (!description) {
				status.textContent = 'Write a description.';
				input.focus();
				return;
			}
			const ok = await send(
				'',
				{ ...pos, icon: selectedIcon, description },
				'Marker saved.',
			);
			if (ok) input.value = '';
		};

		const remove = (m) =>
			send(
				'/delete',
				{ x: m.x, y: m.y, z: m.z, description: m.description },
				'Marker deleted.',
			);

		const open = () => {
			panel.hidden = false;
			addBtn.classList.add('active');
			status.textContent = '';
			refresh();
			input.focus();
		};
		const close = () => {
			panel.hidden = true;
			addBtn.classList.remove('active');
		};

		addBtn.addEventListener('click', () => (panel.hidden ? open() : close()));
		saveBtn.addEventListener('click', save);
		cancelBtn.addEventListener('click', close);
		input.addEventListener('keydown', (event) => {
			if (event.key === 'Enter') save();
			if (event.key === 'Escape') close();
		});
		canvas.addEventListener('click', () => {
			if (!panel.hidden) refresh();
		});
		openMarkerEditor = open;
		refreshMarkerEditor = () => {
			if (!panel.hidden) refresh();
		};
	}

	function buildSetsToolbar(container, setsUrl) {
		const bar = document.createElement('div');
		bar.className = 'marker-sets';
		container.appendChild(bar);
		bar.addEventListener('keydown', (event) => event.stopPropagation());

		const label = document.createElement('span');
		label.className = 'marker-sets-name';
		label.textContent = 'Map:';
		bar.appendChild(label);

		const mapSelect = document.createElement('select');
		mapSelect.title = 'Choose the map to load';
		bar.appendChild(mapSelect);

		const badgeSlot = document.createElement('span');
		bar.appendChild(badgeSlot);

		const newBtn = document.createElement('button');
		newBtn.type = 'button';
		newBtn.textContent = 'New';
		newBtn.title = 'Create a new, empty map';
		bar.appendChild(newBtn);

		const saveAsBtn = document.createElement('button');
		saveAsBtn.type = 'button';
		saveAsBtn.textContent = 'Save as…';
		saveAsBtn.title =
			'Save a copy of this map under another name (markers are saved automatically)';
		bar.appendChild(saveAsBtn);

		const renameBtn = document.createElement('button');
		renameBtn.type = 'button';
		renameBtn.textContent = 'Rename';
		renameBtn.title = 'Rename this map';
		bar.appendChild(renameBtn);

		const deleteBtn = document.createElement('button');
		deleteBtn.type = 'button';
		deleteBtn.textContent = 'Remove';
		deleteBtn.title = 'Remove this map (it goes to the trash)';
		bar.appendChild(deleteBtn);

		const listBtn = document.createElement('button');
		listBtn.type = 'button';
		listBtn.textContent = 'Markers';
		listBtn.title = 'All markers of this map, newest first';
		bar.appendChild(listBtn);

		const exportBtn = document.createElement('button');
		exportBtn.type = 'button';
		exportBtn.textContent = 'Export to Tibia';
		exportBtn.title = 'Write this map to the client minimap (with Tibia closed)';
		bar.appendChild(exportBtn);

		const exportBox = document.createElement('div');
		exportBox.className = 'marker-sets-list';
		exportBox.hidden = true;
		bar.appendChild(exportBox);
		[
			['merge', 'Add to minimap', 'keeps the markers already in the game'],
			['replace', 'Replace all', 'deletes the markers in the game and keeps only the ones from this map'],
		].forEach(([mode, text, help]) => {
			const b = document.createElement('button');
			b.type = 'button';
			b.textContent = text;
			b.title = help;
			b.addEventListener('click', () => exportSet(mode, help));
			exportBox.appendChild(b);
		});

		const msg = document.createElement('div');
		msg.className = 'marker-sets-msg';
		bar.appendChild(msg);

		const listPanel = document.createElement('div');
		listPanel.className = 'marker-list';
		listPanel.hidden = true;
		bar.appendChild(listPanel);
		const listFilter = document.createElement('input');
		listFilter.type = 'search';
		listFilter.placeholder = 'Filter by name or coordinate…';
		listPanel.appendChild(listFilter);
		const listBody = document.createElement('div');
		listBody.className = 'marker-list-body';
		listPanel.appendChild(listBody);

		const fmtDate = (iso) => {
			if (!iso) return '';
			const d = new Date(iso);
			if (isNaN(d)) return '';
			const pad = (n) => String(n).padStart(2, '0');
			return (
				pad(d.getDate()) + '/' + pad(d.getMonth() + 1) + ' ' +
				pad(d.getHours()) + ':' + pad(d.getMinutes())
			);
		};
		const renderList = () => {
			if (listPanel.hidden || !isOwnMap()) return;
			const needle = listFilter.value.trim().toLowerCase();
			const rows = markersData
				.filter((m) => m.source)
				.slice()
				.sort((a, b) => (b.collected_at || '').localeCompare(a.collected_at || ''))
				.filter((m) => {
					if (!needle) return true;
					const text = `${m.description} ${m.x},${m.y},${m.z}`.toLowerCase();
					return text.includes(needle);
				});
			listBody.textContent = '';
			if (!rows.length) {
				const empty = document.createElement('div');
				empty.className = 'marker-list-empty';
				empty.textContent = needle ? 'Nothing found.' : 'This map has no markers yet.';
				listBody.appendChild(empty);
				return;
			}
			rows.forEach((m) => {
				const row = document.createElement('button');
				row.type = 'button';
				row.className = 'marker-list-row';
				row.title = 'Go to ' + m.x + ',' + m.y + ',' + m.z;
				const img = document.createElement('img');
				img.src = iconFile(m.icon);
				img.alt = m.icon;
				row.appendChild(img);
				const name = document.createElement('span');
				name.className = 'marker-list-name';
				name.textContent = m.description || '(no description)';
				row.appendChild(name);
				const coords = document.createElement('span');
				coords.className = 'marker-list-coords';
				coords.textContent = m.x + ',' + m.y + ',' + m.z;
				row.appendChild(coords);
				const when = document.createElement('span');
				when.className = 'marker-list-date';
				when.textContent = fmtDate(m.collected_at);
				row.appendChild(when);
				row.addEventListener('click', () => goToPosition(m.x, m.y, m.z));
				listBody.appendChild(row);
			});
		};
		refreshMarkerList = renderList;
		listFilter.addEventListener('input', renderList);
		listBtn.addEventListener('click', () => {
			listPanel.hidden = !listPanel.hidden;
			listBtn.classList.toggle('active', !listPanel.hidden);
			renderList();
		});

		let clientStatus = null;
		let ownMaps = [];
		const tibiaBadge = (status) => {
			const img = document.createElement('img');
			img.src = TIBIA_ICON_URL;
			img.className = 'tibia-badge';
			img.alt = 'loaded in Tibia';
			img.title =
				'Loaded in the Tibia client (exported at ' +
				status.exported_at.replace('T', ' ').slice(0, 16) +
				(status.mode === 'replace' ? ', replacing all' : ', added') +
				')' +
				(status.changed ? '. The map changed since then: export it again.' : '');
			if (status.changed) img.classList.add('changed');
			return img;
		};

		const render = () => {
			mapSelect.textContent = '';
			const fixed = document.createElement('optgroup');
			fixed.label = 'TibiaMaps';
			[
				['base:markers', 'Global markers'],
				['base:poi', 'Points of Interest'],
				['base:none', 'Blank map'],
			].forEach(([value, text]) => {
				const opt = document.createElement('option');
				opt.value = value;
				opt.textContent = text;
				fixed.appendChild(opt);
			});
			mapSelect.appendChild(fixed);
			const mine = document.createElement('optgroup');
			mine.label = 'My maps';
			ownMaps.forEach((name) => {
				const opt = document.createElement('option');
				opt.value = 'set:' + name;
				const inClient = clientStatus && clientStatus.set === name;
				opt.textContent = name + (inClient ? '  ◀ in Tibia' : '');
				mine.appendChild(opt);
			});
			mapSelect.appendChild(mine);
			mapSelect.value = currentMapKey();
			const own = isOwnMap();
			saveAsBtn.disabled = !own;
			listBtn.disabled = !own;
			if (!own) listPanel.hidden = true;
			renameBtn.disabled = !own;
			deleteBtn.disabled = !own;
			exportBtn.disabled = !own;
			if (!own) exportBox.hidden = true;
			badgeSlot.textContent = '';
			if (own && clientStatus && clientStatus.set === markerSet) {
				badgeSlot.appendChild(tibiaBadge(clientStatus));
			}
		};

		const fetchSets = async () => {
			const res = await fetch(setsUrl);
			const data = await res.json();
			clientStatus = data.client || null;
			ownMaps = data.sets;
			if (isOwnMap() && !ownMaps.includes(markerSet)) {
				setMap('base:none');
			}
			render();
			return data;
		};

		const openMap = async (key) => {
			setMap(key);
			exportBox.hidden = true;
			render();
			await loadMarkers();
			if (refreshMarkerEditor) refreshMarkerEditor();
		};

		mapSelect.addEventListener('change', async () => {
			await openMap(mapSelect.value);
			msg.textContent = isOwnMap()
				? 'Map "' + markerSet + '": only its own markers.'
				: 'TibiaMaps map (read only). To add markers, create or open one of your maps.';
		});

		const postJson = (path, body) =>
			fetch(setsUrl + path, {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify(body),
			});
		const okOrThrow = async (res) => {
			const data = await res.json().catch(() => ({}));
			if (!res.ok) {
				const error = new Error(data.error || res.status);
				error.status = res.status;
				throw error;
			}
			return data;
		};

		newBtn.addEventListener('click', async () => {
			const name = (window.prompt('Name of the new map (starts empty):', '') || '').trim();
			if (!name) return;
			try {
				await okOrThrow(await postJson('/new', { name }));
				await fetchSets();
				await openMap('set:' + name);
				msg.textContent = 'New empty map: ' + name;
			} catch (error) {
				msg.textContent = 'Error: ' + error.message;
			}
		});

		saveAsBtn.addEventListener('click', async () => {
			const name = (
				window.prompt('Save a copy of "' + markerSet + '" as:', '') || ''
			).trim();
			if (!name || name === markerSet) return;
			const save = (overwrite) =>
				fetch(setsUrl + '/save' + setQuery(), {
					method: 'POST',
					headers: { 'Content-Type': 'application/json' },
					body: JSON.stringify({ name, overwrite }),
				});
			try {
				let res = await save(false);
				if (res.status === 409) {
					if (!window.confirm('The map "' + name + '" already exists. Replace it?')) return;
					res = await save(true);
				}
				await okOrThrow(res);
				await fetchSets();
				await openMap('set:' + name);
				msg.textContent = 'Copy saved as: ' + name;
			} catch (error) {
				msg.textContent = 'Error: ' + error.message;
			}
		});

		renameBtn.addEventListener('click', async () => {
			const old = markerSet;
			const name = (window.prompt('New name for "' + old + '":', old) || '').trim();
			if (!name || name === old) return;
			try {
				await okOrThrow(
					await fetch(setsUrl + '/rename' + setQuery(), {
						method: 'POST',
						headers: { 'Content-Type': 'application/json' },
						body: JSON.stringify({ name }),
					}),
				);
				await fetchSets();
				await openMap('set:' + name);
				msg.textContent = 'Renamed: ' + old + ' → ' + name;
			} catch (error) {
				msg.textContent = 'Error: ' + error.message;
			}
		});

		deleteBtn.addEventListener('click', async () => {
			const name = markerSet;
			const ok = window.confirm(
				'Remove the map "' + name + '"?\n\n' +
					'It goes to the trash (data/geospatial/markers-dev/.lixeira) and can be recovered from there.',
			);
			if (!ok) return;
			try {
				await okOrThrow(
					await fetch(setsUrl + '/delete' + setQuery(), {
						method: 'POST',
						headers: { 'Content-Type': 'application/json' },
						body: '{}',
					}),
				);
				await openMap('base:none');
				await fetchSets();
				msg.textContent = 'Removed: ' + name + ' (it is in the trash).';
			} catch (error) {
				msg.textContent = 'Error: ' + error.message;
			}
		});

		const exportSet = async (mode, help) => {
			const ok = window.confirm(
				'Export the map "' + markerSet + '" to the Tibia minimap?\n\n' +
					'Mode: ' + help + '.\n' +
					'Tibia must be CLOSED. The current file is backed up first.',
			);
			if (!ok) return;
			msg.textContent = 'Exporting…';
			try {
				const data = await okOrThrow(
					await fetch(setsUrl + '/export' + setQuery(), {
						method: 'POST',
						headers: { 'Content-Type': 'application/json' },
						body: JSON.stringify({ mode }),
					}),
				);
				exportBox.hidden = true;
				await fetchSets();
				msg.textContent =
					'Exported: ' + data.sent + ' markers; now in the game: ' + data.after +
					' (before: ' + data.before + '). Backup saved.';
			} catch (error) {
				msg.textContent = 'Error: ' + error.message;
			}
		};
		exportBtn.addEventListener('click', () => {
			exportBox.hidden = !exportBox.hidden;
		});

		render();
		fetchSets().catch(() => {
			msg.textContent = 'Could not list the maps.';
		});
	}

	async function buildTierPanel(container, respawnsUrl) {
		const LEVELS = ['Beginner', 'Adept', 'Expert', 'Master'];
		const CLOSE_DELAY = 450;
		let data;
		try {
			const res = await fetch(respawnsUrl);
			if (!res.ok) return;
			data = await res.json();
		} catch (error) {
			return;
		}

		const el = (tag, className, parent, text) => {
			const node = document.createElement(tag);
			if (className) node.className = className;
			if (text !== undefined) node.textContent = text;
			if (tag === 'button') node.type = 'button';
			if (parent) parent.appendChild(node);
			return node;
		};
		const iconUrl = (c) => `${PATH_PREFIX}_img/creatures/${c.race_id}.png`;
		const addIcon = (c, parent) => {
			const slot = el('span', 'tier-icon', parent);
			const img = el('img', '', slot);
			img.loading = 'lazy';
			img.alt = '';
			img.addEventListener('error', () => img.remove());
			img.src = iconUrl(c);
		};

		const panel = el('div', 'tier-panel', container);
		const body = el('div', 'tier-body', panel);
		body.hidden = true;
		const top = el('div', 'tier-top', body);
		const filter = el('input', '', top);
		filter.type = 'search';
		filter.placeholder = 'Filter creatures…';
		const placesBox = el('div', 'tier-places', top);
		const list = el('div', 'tier-list', body);
		const bar = el('div', 'tier-bar', panel);
		const chip = el('span', 'tier-chip', bar);
		chip.hidden = true;

		let level = null;
		let selected = null;
		let closeTimer = null;

		const setOpen = (open) => {
			clearTimeout(closeTimer);
			body.hidden = !open;
			if (!open && panel.contains(document.activeElement)) {
				document.activeElement.blur();
			}
		};

		const overview = (c) => {
			const inView = c.points.some(
				([x, y, z]) =>
					z === currentFloor &&
					Math.abs(x - centerX) * zoomCurrentScale < canvas.width / 2 &&
					Math.abs(y - centerY) * zoomCurrentScale < canvas.height / 2,
			);
			if (inView) return;
			const top = c.places[0];
			panTargetX = null;
			panTargetY = null;
			zoomLevel = 0;
			zoomTargetScale = zoomCurrentScale = ZOOM_SCALES[0];
			zoomPivotGameX = zoomPivotGameY = null;
			const center = clampCenter(top.x, top.y, zoomCurrentScale);
			centerX = center.x;
			centerY = center.y;
			crosshairX = top.x;
			crosshairY = top.y;
			setFloor(top.z);
		};

		const select = (c) => {
			selected = c;
			chip.textContent = '';
			chip.hidden = !c;
			placesBox.textContent = '';
			if (!c) {
				showRespawns(null);
				renderList();
				return;
			}
			const icon = new Image();
			icon.src = iconUrl(c);
			showRespawns({ name: c.name, icon, points: c.points });
			overview(c);

			addIcon(c, chip);
			el('span', '', chip, `${c.name} (${c.spawn_count})`);
			const clear = el('button', '', chip, '×');
			clear.title = 'Hide respawns';
			clear.addEventListener('click', () => select(null));

			el('div', 'tier-places-title', placesBox, `${c.name}: ${c.spawn_count} spawns`);
			c.places.forEach((p) => {
				const b = el(
					'button', '', placesBox,
					`${p.region} ${formatFloor(p.z)} (${p.count})`,
				);
				b.title = `Go to ${p.x},${p.y},${p.z}`;
				b.addEventListener('click', () => goToPosition(p.x, p.y, p.z));
			});
			placesBox.scrollTop = 0;
			renderList();
		};

		const renderList = () => {
			const needle = filter.value.trim().toLowerCase();
			const shown = data.creatures.filter(
				(c) => c.levels.includes(level) && c.name.toLowerCase().includes(needle),
			);
			const scroll = list.scrollTop;
			list.textContent = '';
			const group = (tier, creatures) => {
				if (!creatures.length) return;
				const row = el('div', 'tier-row', list);
				const head = el('div', 'tier-head', row);
				head.title = tier
					? `Tier ${tier} on Tibiopedia.pl`
					: 'Not in the Tibiopedia.pl tier list';
				el('b', `tier-badge tier-${tier || 'none'}`, head, tier || '?');
				el('span', '', head, (tier ? '' : 'Not ranked · ') + creatures.length);
				const grid = el('div', 'tier-grid', row);
				creatures
					.sort((a, b) => a.name.localeCompare(b.name))
					.forEach((c) => {
						const b = el('button', 'tier-creature', grid);
						addIcon(c, b);
						el('span', 'tier-name', b, c.name);
						b.title = c.spawn_count
							? `${c.name}: ${c.spawn_count} spawns (${c.difficulty}, ${c.occurrence})`
							: `${c.name}: no respawn positions yet`;
						b.disabled = !c.spawn_count;
						b.classList.toggle('selected', selected === c);
						b.addEventListener('click', () => select(selected === c ? null : c));
					});
			};
			data.tiers.forEach((tier) => {
				group(tier, shown.filter((c) => c.tier === tier));
			});
			group(null, shown.filter((c) => !c.tier));
			if (!shown.length) el('div', 'tier-empty', list, 'Nothing found.');
			list.scrollTop = scroll;
		};

		const buttons = LEVELS.map((name) => {
			const b = el('button', 'tier-level', bar, name);
			b.title = `${name} task creatures by how easy they are to find`;
			b.addEventListener('click', () => {
				if (level === name && !body.hidden) {
					setOpen(false);
					return;
				}
				if (level !== name) {
					level = name;
					buttons.forEach((o) => o.classList.toggle('active', o === b));
					list.scrollTop = 0;
					renderList();
				}
				setOpen(true);
			});
			return b;
		});

		panel.addEventListener('pointerenter', (event) => {
			clearTimeout(closeTimer);
			if (event.pointerType === 'mouse' && level) setOpen(true);
		});
		panel.addEventListener('pointerleave', (event) => {
			if (event.pointerType !== 'mouse') return;
			clearTimeout(closeTimer);
			closeTimer = setTimeout(() => setOpen(false), CLOSE_DELAY);
		});
		canvas.addEventListener('pointerdown', () => setOpen(false));
		filter.addEventListener('input', renderList);
		panel.addEventListener('wheel', (event) => event.stopPropagation());
		panel.addEventListener('keydown', (event) => {
			event.stopPropagation();
			if (event.key === 'Escape') setOpen(false);
		});
	}

	// Global keyboard shortcuts.
	document.documentElement.addEventListener('keydown', (event) => {
		const key = event.key.toLowerCase();
		if (
			event.altKey ||
			event.ctrlKey ||
			event.metaKey ||
			(event.shiftKey && key !== '+' && key !== '=')
		) {
			return;
		}

		if (['arrowup', 'arrowdown', 'arrowleft', 'arrowright'].includes(key)) {
			event.preventDefault();
		}

		const panDelta = 40; // Pixels to pan.
		if (zoomCurrentScale !== undefined) {
			const mapDelta = panDelta / zoomCurrentScale;

			if (!panTargetX || !panTargetY) {
				panTargetX = centerX;
				panTargetY = centerY;
			}

			if (key === 'arrowup') {
				panTargetY -= mapDelta;
			}
			if (key === 'arrowdown') {
				panTargetY += mapDelta;
			}
			if (key === 'arrowleft') {
				panTargetX -= mapDelta;
			}
			if (key === 'arrowright') {
				panTargetX += mapDelta;
			}
		}

		if (key === 'f') {
			togglePseudoFullscreen();
		}
		if (key === 'escape' && pseudoFullscreenEnabled) {
			togglePseudoFullscreen();
		}
		if (key === 'c') {
			centerX = crosshairX;
			centerY = crosshairY;
			panTargetX = null;
			panTargetY = null;
			draw();
		}
		if (key === 'a') {
			toggleAreas();
		}
		if (key === 'n' && openMarkerEditor) {
			event.preventDefault();
			openMarkerEditor();
		}
		if (key === 'g') {
			toggleGrid();
		}
		if (key === 'e') {
			toggleExiva();
		}
		if (key === 'm') {
			toggleMarkers();
		}
		if (key === 'p') {
			toggleMapType();
		}
		if (key === 'k') {
			setFloor(currentFloor - 1);
		}
		if (key === 'j') {
			setFloor(currentFloor + 1);
		}
		if (key === 'l') {
			setFloor(7);
		}
		if (key === '=' || key === '+') {
			zoomTo(zoomLevel + 1);
		}
		if (key === '-') {
			zoomTo(zoomLevel - 1);
		}
	});

	window.addEventListener('popstate', function () {
		const pos = getUrlPosition();
		if (pos.floor !== currentFloor) {
			setFloor(pos.floor);
		}
		if (pos.zoom !== zoomLevel) {
			zoomTo(pos.zoom);
		}
		const clamped = clampCenter(pos.x, pos.y, ZOOM_SCALES[zoomLevel]);
		centerX = clamped.x;
		centerY = clamped.y;
		crosshairX = centerX;
		crosshairY = centerY;
		draw();
		if (isEmbed && fullscreenBtn) {
			fullscreenBtn.href = unembed(location.href);
		}
	});

	// Boot map.
	window.addEventListener('DOMContentLoaded', initMap);
})();
