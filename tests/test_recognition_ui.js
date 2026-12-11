const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

class Element {
    constructor() {
        this.style = {};
        this.children = [];
        this.attributes = {};
        this._text = '';
    }

    set textContent(value) {
        this._text = value;
        this.children = [];
    }

    get textContent() {
        return this._text;
    }

    appendChild(child) {
        this.children.push(child);
    }

    setAttribute(name, value) {
        this.attributes[name] = value;
    }
}

const elements = {};
const fetchCalls = [];
const document = {
    getElementById(id) {
        if (!elements[id]) elements[id] = new Element();
        return elements[id];
    },
    createElement() {
        return new Element();
    }
};
const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');
assert(html.includes('<h3 id="leftGripperHeading">Left Gripper</h3>'));
assert(html.includes('<h3 id="rightGripperHeading">Right Gripper</h3>'));
for (const side of ['left', 'right']) {
    for (const [suffix, label] of [
        ['OpenBtn', 'Open'],
        ['CloseBtn', 'Close'],
        ['RotateLeftBtn', 'Rotate Left'],
        ['RotateRightBtn', 'Rotate Right']
    ]) {
        assert.match(html, new RegExp(
            `id="${side}${suffix}"[\\s\\S]*?>\\s*${label}\\s*<`));
    }
}
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
let fetchResult;
const context = {
    document,
    window: {},
    fetch: url => {
        fetchCalls.push(url);
        return fetchResult;
    },
    setTimeout: () => 1,
    clearTimeout: () => {}
};
vm.createContext(context);
vm.runInContext(script, context);

async function main() {
    fetchResult = Promise.resolve({ok: true, text: async () => ''});
    await context.setGripper('left', 'rotate-left');
    assert.strictEqual(fetchCalls[0], '/gripper?side=left&action=rotate-left');
    assert.strictEqual(elements.leftOpenBtn.disabled, false);
    await context.setGripper('right', 'rotate-right');
    assert.strictEqual(fetchCalls[1], '/gripper?side=right&action=rotate-right');
    assert.strictEqual(elements.status.textContent, 'Right gripper rotated right');

    fetchResult = Promise.resolve({ok: false, text: async () => 'Servo unavailable'});
    await context.setGripper('left', 'open');
    assert.strictEqual(elements.status.textContent,
        'Gripper control failed: Servo unavailable');

    const rows = [['R', 'G', 'Y'], ['W', 'R', 'Y'], ['O', 'B', '?']];
    fetchResult = Promise.resolve({ok: true, json: async () => rows});
    await context.recognizeColors();
    const face = elements.cubeFace;
    assert.strictEqual(elements.recognitionResult.style.display, 'block');
    assert.deepStrictEqual(face.children.map(tile => tile.textContent), rows.flat());
    assert.deepStrictEqual(face.children.map(tile => tile.style.backgroundColor), [
        '#d32f2f', '#168344', '#ffeb3b',
        '#ffffff', '#d32f2f', '#ffeb3b',
        '#ff8c00', '#1565c0', '#808080'
    ]);
    assert.strictEqual(face.attributes['aria-label'],
        'Recognized cube face: red, green, yellow; white, red, yellow; orange, blue, unknown');

    fetchResult = Promise.resolve({ok: true, json: async () => [['R']]});
    await context.recognizeColors();
    assert.strictEqual(elements.recognitionResult.style.display, 'none');
    assert.strictEqual(elements.status.textContent, 'Recognition failed: Invalid recognition result');

    let resolveFetch;
    fetchResult = new Promise(resolve => { resolveFetch = resolve; });
    const pending = context.recognizeColors();
    context.resetCrop();
    resolveFetch({ok: true, json: async () => rows});
    await pending;
    assert.strictEqual(elements.recognitionResult.style.display, 'none');
    assert.strictEqual(elements.recognizeBtn.disabled, false);
}

main().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
