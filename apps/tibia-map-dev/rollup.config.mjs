import resolve from '@rollup/plugin-node-resolve';
import commonjs from '@rollup/plugin-commonjs';
import terser from '@rollup/plugin-terser';
import postcss from 'rollup-plugin-postcss';
import copy from 'rollup-plugin-copy';
import del from 'rollup-plugin-delete';
import serve from 'rollup-plugin-serve';
import livereload from 'rollup-plugin-livereload';
import autoprefixer from 'autoprefixer';
import cssnano from 'cssnano';

const isWatch = process.env.ROLLUP_WATCH === 'true';

const BUILD = Date.now().toString(36);
const versioned = (html) =>
	html.replace(/(map\.js|map\.css|respawns\.json)"/g, `$1?v=${BUILD}"`);

export default {
	input: 'src/index.js',
	output: {
		file: 'dist/map.js',
		format: 'iife',
		sourcemap: !isWatch,
	},
	plugins: [
		// Clean the dist directory before build.
		del({ targets: 'dist/*' }),

		// Resolve node modules and convert CommonJS to ES modules.
		resolve(),
		commonjs(),

		// Bundle and minify CSS, extracting it to dist/map.css.
		postcss({
			extract: 'map.css',
			minimize: true,
			plugins: [autoprefixer(), cssnano()],
		}),

		// Minify the output JS bundle.
		terser(),

		// Copy and transform assets.
		copy({
			targets: [
				{
					src: ['src/index.html', 'src/small.html', 'src/embed.html'],
					dest: 'dist',
					transform: (contents) =>
						versioned(contents.toString().replace(/\.\.\/dist\//g, '')),
				},
				{
					src: 'src/index.html',
					dest: 'dist/embed',
					transform: (contents) =>
						versioned(contents.toString().replace(/\.\.\/dist\//g, '../')),
				},
				{
					src: 'src/_css/*.png',
					dest: 'dist',
				},
				{
					src: 'src/_img/marker-icons/*.png',
					dest: 'dist/_img/marker-icons',
				},
				{
					src: 'src/_img/tibia-client.png',
					dest: 'dist/_img',
				},
				{
					src: 'src/_json/areas.json',
					dest: 'dist/_json',
					transform: (contents) =>
						JSON.stringify(JSON.parse(contents.toString())),
				},
				{
					src: '../../data/geospatial/respawns/creatures.json',
					dest: 'dist/_json',
					rename: 'respawns.json',
					transform: (contents) => {
						const data = JSON.parse(contents.toString());
						data.creatures.forEach((c) => {
							c.points = c.spawns.map((s) => s.split(',').map(Number));
							delete c.spawns;
						});
						return JSON.stringify(data);
					},
				},
				{
					src: '../../data/raw/creature-icons/*.png',
					dest: 'dist/_img/creatures',
				},
				{
					src: 'src/favicon.ico',
					dest: 'dist',
				},
			],
		}),

		// Start dev server in watch mode.
		isWatch &&
			serve({
				contentBase: 'dist',
				port: 10015,
				open: true,
			}),

		// Reload browser on changes in watch mode.
		isWatch && livereload('dist'),
	].filter(Boolean),
};
