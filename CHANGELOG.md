# Changelog

## [1.2.0](https://github.com/openfoodfacts/score-my-recipe/compare/v1.1.2...v1.2.0) (2026-12-15)


### Features

* french environmental score experiment ([#151](https://github.com/openfoodfacts/score-my-recipe/issues/151)) ([ca69308](https://github.com/openfoodfacts/score-my-recipe/commit/ca693080fee3042d206927dc0740ce864c8623f6)), closes [#110](https://github.com/openfoodfacts/score-my-recipe/issues/110)


### Bug Fixes

* discard obsolete ingredient quantity conversions queries ([#135](https://github.com/openfoodfacts/score-my-recipe/issues/135)) ([194d720](https://github.com/openfoodfacts/score-my-recipe/commit/194d720c7bff8a74691d70295f2f857b981a800c))
* discard stale ingredient autocomplete results ([#138](https://github.com/openfoodfacts/score-my-recipe/issues/138)) ([8f9ef77](https://github.com/openfoodfacts/score-my-recipe/commit/8f9ef77e2e83915c17bf6c572da6f426dfa3d4eb))

## [1.1.2](https://github.com/openfoodfacts/score-my-recipe/compare/v1.1.1...v1.1.2) (2026-12-10)


### Bug Fixes

* fix container deploy server ([#162](https://github.com/openfoodfacts/score-my-recipe/issues/162)) ([7816d63](https://github.com/openfoodfacts/score-my-recipe/commit/7816d63a52b068230b53d3c43aa17b96a47027e2))

## [1.1.1](https://github.com/openfoodfacts/score-my-recipe/compare/v1.1.0...v1.1.1) (2026-12-10)


### Features

* ingredients navigation arrows on mobile ([#159](https://github.com/openfoodfacts/score-my-recipe/issues/159)) ([2ff1d70](https://github.com/openfoodfacts/score-my-recipe/commit/2ff1d703ea0ef1a258f6b353470f5b9879d0b810))


### Miscellaneous Chores

* release 1.1.1 ([#157](https://github.com/openfoodfacts/score-my-recipe/issues/157)) ([2089b8f](https://github.com/openfoodfacts/score-my-recipe/commit/2089b8f18c55739654813d62c9864d11fb0f23a4))

## [1.1.0](https://github.com/openfoodfacts/score-my-recipe/compare/v1.0.0...v1.1.0) (2026-12-10)


### Features

* scroll to top when user asks score computation ([#152](https://github.com/openfoodfacts/score-my-recipe/issues/152)) ([0907677](https://github.com/openfoodfacts/score-my-recipe/commit/0907677c18ebc934a782368a8aa36ecfcbe784b0))

## 1.0.0 (2026-12-10)


### ⚠ BREAKING CHANGES

* move all api bodys to camelCase ([#145](https://github.com/openfoodfacts/score-my-recipe/issues/145))

### Features

* Account for distances in green score computation ([#55](https://github.com/openfoodfacts/score-my-recipe/issues/55)) ([d2c87e3](https://github.com/openfoodfacts/score-my-recipe/commit/d2c87e39289d8626a0d717862851ae24f0e2db29))
* add a marker on ingredients that are scorable (in ingredient selection) ([#69](https://github.com/openfoodfacts/score-my-recipe/issues/69)) ([6a36fc2](https://github.com/openfoodfacts/score-my-recipe/commit/6a36fc288fa3991881fe6a2102a5c38cc25f7363))
* add a warmup for caches ([#85](https://github.com/openfoodfacts/score-my-recipe/issues/85)) ([23f0c41](https://github.com/openfoodfacts/score-my-recipe/commit/23f0c41f4d8cf3e1bdc5b22bc8e326097a451fb8))
* add dev setup shell script for Linux and macOS ([#11](https://github.com/openfoodfacts/score-my-recipe/issues/11)) ([5dfbf1b](https://github.com/openfoodfacts/score-my-recipe/commit/5dfbf1b3ca31a921fa6f7dcd560e4e14455dd1b7))
* add FastAPI backend with uv setup and dev quick start docs ([8de4f08](https://github.com/openfoodfacts/score-my-recipe/commit/8de4f0806103a105e3ea0df8da60c9a00fe6e19b))
* Add language change support ([#46](https://github.com/openfoodfacts/score-my-recipe/issues/46)) ([732ff31](https://github.com/openfoodfacts/score-my-recipe/commit/732ff31957235431572ea9f449e66b3b24e1f79a))
* add matomo instrumentation ([#76](https://github.com/openfoodfacts/score-my-recipe/issues/76)) ([7e5e4e4](https://github.com/openfoodfacts/score-my-recipe/commit/7e5e4e4dfd4ef57fcd5808708163363e026f3954))
* add season in green-score computation ([#62](https://github.com/openfoodfacts/score-my-recipe/issues/62)) ([211d026](https://github.com/openfoodfacts/score-my-recipe/commit/211d0260dbb30bd428485ae650382288ca7e4586))
* also match on synonyms ([#27](https://github.com/openfoodfacts/score-my-recipe/issues/27)) ([5bd9d97](https://github.com/openfoodfacts/score-my-recipe/commit/5bd9d974b9e396a8fcdf56ff718cac8f961feb69))
* better warning on non matched ingredients and empty weight ([#90](https://github.com/openfoodfacts/score-my-recipe/issues/90)) ([8467b82](https://github.com/openfoodfacts/score-my-recipe/commit/8467b826dc70ba7feeeacfa9e3add956d03b918e))
* Compute green score - first iteration ([#28](https://github.com/openfoodfacts/score-my-recipe/issues/28)) ([cfbab94](https://github.com/openfoodfacts/score-my-recipe/commit/cfbab94ec0925b1ef4231f3ee408fe7a93c233b1))
* configurable log level ([#88](https://github.com/openfoodfacts/score-my-recipe/issues/88)) ([8b969d0](https://github.com/openfoodfacts/score-my-recipe/commit/8b969d04183b0025d5e8b4ba1f6a59383e46efaf))
* Create technical-architecture.md ([#49](https://github.com/openfoodfacts/score-my-recipe/issues/49)) ([7bdee3d](https://github.com/openfoodfacts/score-my-recipe/commit/7bdee3de4382bee2574253bf2a451ad65694f8a2))
* crowdin + files ([#77](https://github.com/openfoodfacts/score-my-recipe/issues/77)) ([9ce252a](https://github.com/openfoodfacts/score-my-recipe/commit/9ce252a5efa5d496a68ae058ae21ef707e1de03e))
* display quantities in various units (+ supporting API changes) ([#97](https://github.com/openfoodfacts/score-my-recipe/issues/97)) ([58391aa](https://github.com/openfoodfacts/score-my-recipe/commit/58391aa9f4fbc7a12d5a08348ae61e3ddad4eeec)), closes [#41](https://github.com/openfoodfacts/score-my-recipe/issues/41)
* enable sharing recipes ([#139](https://github.com/openfoodfacts/score-my-recipe/issues/139)) ([3ff6bf2](https://github.com/openfoodfacts/score-my-recipe/commit/3ff6bf2dd498d4734852e4f4627ae5a65a7fcbd6))
* EPI score for origins + fix labels edge case ([#50](https://github.com/openfoodfacts/score-my-recipe/issues/50)) ([2efe413](https://github.com/openfoodfacts/score-my-recipe/commit/2efe413d6235a53c596b6dd29b9885ef598c1347))
* first draft home page ([#7](https://github.com/openfoodfacts/score-my-recipe/issues/7)) ([bdb087e](https://github.com/openfoodfacts/score-my-recipe/commit/bdb087e12e1a8d2c9a146c5071a33c68d0ef60fb))
* free text ingredient ([#128](https://github.com/openfoodfacts/score-my-recipe/issues/128)) ([cba33b1](https://github.com/openfoodfacts/score-my-recipe/commit/cba33b1e751ac8d49276b897b928982ef39d12b9))
* **frontend:** add landing pages for canteens and recipe API startups ([#136](https://github.com/openfoodfacts/score-my-recipe/issues/136)) ([1acef02](https://github.com/openfoodfacts/score-my-recipe/commit/1acef02b3b9f733e0ac8a12789969a76a2f8b244))
* ingredients list API ([#26](https://github.com/openfoodfacts/score-my-recipe/issues/26)) ([c3c087d](https://github.com/openfoodfacts/score-my-recipe/commit/c3c087db02c8f267cfa21b70020e8f9977cf2a10))
* Ingredients list draft ([#12](https://github.com/openfoodfacts/score-my-recipe/issues/12)) ([ab90310](https://github.com/openfoodfacts/score-my-recipe/commit/ab903101b2f34fb89757a2936fd1ebb87b067216))
* labels and origins parsing in text recipe ([#65](https://github.com/openfoodfacts/score-my-recipe/issues/65)) ([e00be0e](https://github.com/openfoodfacts/score-my-recipe/commit/e00be0ee5e8155d209b9c2e3557831898afd3783))
* labels list ([#25](https://github.com/openfoodfacts/score-my-recipe/issues/25)) ([51ccdce](https://github.com/openfoodfacts/score-my-recipe/commit/51ccdceed2de46925098adfe575cdc07689346c4))
* mention ademe funding + ademe logo  ([#150](https://github.com/openfoodfacts/score-my-recipe/issues/150)) ([90907a4](https://github.com/openfoodfacts/score-my-recipe/commit/90907a4f369c1680cbcf81cb28a970853269bb96)), closes [#143](https://github.com/openfoodfacts/score-my-recipe/issues/143)
* more pragmatic translations ([#89](https://github.com/openfoodfacts/score-my-recipe/issues/89)) ([6423f82](https://github.com/openfoodfacts/score-my-recipe/commit/6423f8201b598d9cfc375f340b14d47d9cfdda16))
* move all api bodys to camelCase ([#145](https://github.com/openfoodfacts/score-my-recipe/issues/145)) ([ae6de25](https://github.com/openfoodfacts/score-my-recipe/commit/ae6de258d0e1d2a046ea9c399b9b3040946ba721)), closes [#140](https://github.com/openfoodfacts/score-my-recipe/issues/140)
* onboarding improvements ([#64](https://github.com/openfoodfacts/score-my-recipe/issues/64)) ([cd80b5c](https://github.com/openfoodfacts/score-my-recipe/commit/cd80b5c0e7b61a42768d843c36ea6b9ec1a36c40))
* origins list ([#22](https://github.com/openfoodfacts/score-my-recipe/issues/22)) ([9e1c345](https://github.com/openfoodfacts/score-my-recipe/commit/9e1c345c8e8b162746324f0aab319ee4e0497e64))
* parse ingredients ([#18](https://github.com/openfoodfacts/score-my-recipe/issues/18)) ([86594f6](https://github.com/openfoodfacts/score-my-recipe/commit/86594f69e2e671bf48926eb0c77e49f9ee5998df))
* prefill seasonality and fresh plant status from taxonomy ([#94](https://github.com/openfoodfacts/score-my-recipe/issues/94)) ([c25f0a9](https://github.com/openfoodfacts/score-my-recipe/commit/c25f0a9fc121827ed4f7e29c580358f448deac97)), closes [#86](https://github.com/openfoodfacts/score-my-recipe/issues/86)
* quantities change handling (API) ([#63](https://github.com/openfoodfacts/score-my-recipe/issues/63)) ([875fb26](https://github.com/openfoodfacts/score-my-recipe/commit/875fb2650ecd917940e563d4dcaafb9ff36170e0))
* rework layout ([#134](https://github.com/openfoodfacts/score-my-recipe/issues/134)) ([5299827](https://github.com/openfoodfacts/score-my-recipe/commit/52998271bf36893108877a749e2d5b40a0ccc982))
* signal ingredients that are not scored ([#33](https://github.com/openfoodfacts/score-my-recipe/issues/33)) ([0c37a0d](https://github.com/openfoodfacts/score-my-recipe/commit/0c37a0df5c1f4b1fa8957fd8045a3d1212dc7227))
* store recipes ([#120](https://github.com/openfoodfacts/score-my-recipe/issues/120)) ([e5e856a](https://github.com/openfoodfacts/score-my-recipe/commit/e5e856a99f41b1283043719d661a9444533608db))
* suggesting scored ingredients ([#34](https://github.com/openfoodfacts/score-my-recipe/issues/34)) ([1abbcb5](https://github.com/openfoodfacts/score-my-recipe/commit/1abbcb5c4814f64d78cba1ea6c54ce5f7bcb3c29))
* support for CSV copy pasting ([#118](https://github.com/openfoodfacts/score-my-recipe/issues/118)) ([1e09a58](https://github.com/openfoodfacts/score-my-recipe/commit/1e09a5808b3eb24fc0ee3ced14625638fa23cd22))
* Tags suggestion ([#16](https://github.com/openfoodfacts/score-my-recipe/issues/16)) ([242bcf1](https://github.com/openfoodfacts/score-my-recipe/commit/242bcf127ee63642901a3be62d42236cdb72e5a2))
* taking labels into consideration in green-score computation ([#48](https://github.com/openfoodfacts/score-my-recipe/issues/48)) ([a5462e0](https://github.com/openfoodfacts/score-my-recipe/commit/a5462e0ebd605f1b104ce2f429723a286e44c6ff))
* translatable notes ([#113](https://github.com/openfoodfacts/score-my-recipe/issues/113)) ([786f8f3](https://github.com/openfoodfacts/score-my-recipe/commit/786f8f33cf07c5bac7a2413cc2c2f95f2541b97c))


### Bug Fixes

* avoid having english translations in every files ([#124](https://github.com/openfoodfacts/score-my-recipe/issues/124)) ([5ad0b64](https://github.com/openfoodfacts/score-my-recipe/commit/5ad0b6451e43db6a6134360e9dc7eb5bd0ef59ff))
* better handling of free input values ([#84](https://github.com/openfoodfacts/score-my-recipe/issues/84)) ([4234b95](https://github.com/openfoodfacts/score-my-recipe/commit/4234b95da9e414c9ec4ea23b4dbbf3709d3f9a12))
* change wording to make it less catering centric ([#17](https://github.com/openfoodfacts/score-my-recipe/issues/17)) ([1a848d8](https://github.com/openfoodfacts/score-my-recipe/commit/1a848d8ab61c31a175c732a1b482ea1a209262ee))
* epi modifiers should not be accounted if there is a label bonus ([#66](https://github.com/openfoodfacts/score-my-recipe/issues/66)) ([0fdb898](https://github.com/openfoodfacts/score-my-recipe/commit/0fdb8987c429f2abe6d45ae3a4f5d7ff057ba1d1))
* keep ingredient edits open after a previous field blurs ([#127](https://github.com/openfoodfacts/score-my-recipe/issues/127)) ([5dee5bc](https://github.com/openfoodfacts/score-my-recipe/commit/5dee5bc0f2816500a9581a0ba6124c459ee13847))
* logo in dark mode ([#72](https://github.com/openfoodfacts/score-my-recipe/issues/72)) ([3167d13](https://github.com/openfoodfacts/score-my-recipe/commit/3167d13831d62773139377934684d47b1af143c4))
* minor bug on links ([#15](https://github.com/openfoodfacts/score-my-recipe/issues/15)) ([26a329c](https://github.com/openfoodfacts/score-my-recipe/commit/26a329c3ce8771cee587142a5b35548e665a7aaa))
* prefer an ingredient's own Agribalyse match ([#117](https://github.com/openfoodfacts/score-my-recipe/issues/117)) ([7f872cf](https://github.com/openfoodfacts/score-my-recipe/commit/7f872cf03e6b113a4752f95f7537030e1d981859))
* replace React landing page with simple Svelte-compatible HTML ([#10](https://github.com/openfoodfacts/score-my-recipe/issues/10)) ([18ae035](https://github.com/openfoodfacts/score-my-recipe/commit/18ae0350f8b9531a1913db28cd20be90ac96ae2e))
* revert bad suggestion ([#20](https://github.com/openfoodfacts/score-my-recipe/issues/20)) ([ddb2d94](https://github.com/openfoodfacts/score-my-recipe/commit/ddb2d946a9abd50a242b3eeda8434df9f3227f08))
* some fix to initial frontend setup ([#5](https://github.com/openfoodfacts/score-my-recipe/issues/5)) ([f1411f6](https://github.com/openfoodfacts/score-my-recipe/commit/f1411f64393bc465fa7525fc6f7de7d071d6677e))
* typo ([170dd4a](https://github.com/openfoodfacts/score-my-recipe/commit/170dd4a1ff4581204e0e999a4503d6330ed1bce0))
* typo in footer ([#13](https://github.com/openfoodfacts/score-my-recipe/issues/13)) ([9bbc794](https://github.com/openfoodfacts/score-my-recipe/commit/9bbc794c3e82a480047c284d93141078ed6b7ec6))
* use interface language to parse recipe ([#38](https://github.com/openfoodfacts/score-my-recipe/issues/38)) ([ad7a170](https://github.com/openfoodfacts/score-my-recipe/commit/ad7a170e3abff57ba12f9e789aa535062a7df39c))
* warn when an ingredient label is not scored ([#119](https://github.com/openfoodfacts/score-my-recipe/issues/119)) ([212c7b8](https://github.com/openfoodfacts/score-my-recipe/commit/212c7b806eb73f4a55c6018621af83659825bd0f))
