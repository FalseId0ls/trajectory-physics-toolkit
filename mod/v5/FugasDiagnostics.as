package {
    import flash.display.Shape;
    import flash.display.Sprite;
    import flash.display.Stage;
    import flash.events.Event;
    import flash.events.MouseEvent;
    import flash.events.UncaughtErrorEvent;
    import flash.net.SharedObject;
    import flash.text.TextField;
    import flash.text.TextFormat;
    import flash.utils.getTimer;

    /** Native display-list diagnostics: independent of Starling/menu startup. */
    public final class FugasDiagnostics {
        private static var nativeStage:Stage;
        private static var layer:Sprite;
        private static var button:Sprite;
        private static var targetPanel:Sprite;
        private static var targetCallback:Function;
        private static var label:TextField;
        private static var status:TextField;
        private static var boot:TextField;
        private static var paths:Shape;
        private static var action:Function;
        private static var history:Array = [];
        private static var lastCheckpoint:String = "not attached";

        private static function field(size:int, color:uint):TextField {
            var text:TextField = new TextField();
            text.defaultTextFormat = new TextFormat("_sans", size, color);
            text.mouseEnabled = false;
            text.multiline = true;
            text.wordWrap = true;
            return text;
        }

        public static function attach(root:Sprite):void {
            if (nativeStage || !root.stage) return;
            nativeStage = root.stage;
            layer = new Sprite();
            layer.mouseEnabled = false;
            paths = new Shape();
            layer.addChild(paths);
            boot = field(16, 0xFFE082);
            boot.background = true;
            boot.backgroundColor = 0x20242A;
            boot.height = 78;
            layer.addChild(boot);
            button = new Sprite();
            button.buttonMode = true;
            button.mouseChildren = false;
            button.graphics.beginFill(0x1565C0, .95);
            button.graphics.drawRoundRect(0, 0, 180, 48, 12);
            button.graphics.endFill();
            label = field(21, 0xFFFFFF);
            label.text = "Aim menu";
            label.width = 176;
            label.height = 36;
            label.x = 10; label.y = 9;
            button.addChild(label);
            button.addEventListener(MouseEvent.CLICK, onClick);
            layer.addChild(button);
            targetPanel = new Sprite();
            targetPanel.visible = false;
            targetPanel.mouseEnabled = true;
            targetPanel.mouseChildren = true;
            // Do not let taps in the menu reach game-stage mouse handlers.
            targetPanel.addEventListener(MouseEvent.MOUSE_DOWN, blockTargetPanelInput);
            targetPanel.addEventListener(MouseEvent.MOUSE_UP, blockTargetPanelInput);
            targetPanel.addEventListener(MouseEvent.CLICK, blockTargetPanelInput);
            layer.addChild(targetPanel);
            status = field(17, 0xFFFFFF);
            status.background = true;
            status.backgroundColor = 0x20242A;
            // Multiline aim details now include ally risk and estimated
            // Mortar HP loss; leave enough vertical space for both.
            status.height = 104;
            layer.addChild(status);
            // Put the target menu above the status, button and game overlay
            // so its options receive touch/mouse input.
            layer.setChildIndex(targetPanel, layer.numChildren - 1);
            nativeStage.addChild(layer);
            root.loaderInfo.uncaughtErrorEvents.addEventListener(
                UncaughtErrorEvent.UNCAUGHT_ERROR, onError, true, 2147483647);
            nativeStage.addEventListener(Event.RESIZE, layout);
            nativeStage.addEventListener(Event.ENTER_FRAME, keepVisible);
            layout();
            mark("v5: MobileMain.init");
            setStatus("Waiting for game startup. Analysis does not connect until tapped.");
        }

        private static function layout(event:Event = null):void {
            if (!nativeStage) return;
            boot.x = 12; boot.y = 12;
            boot.width = Math.max(180, nativeStage.stageWidth - 24);
            button.x = 16; button.y = Math.max(94, nativeStage.stageHeight - 66);
            if (targetPanel) {
                targetPanel.x = button.x;
                targetPanel.y = Math.max(84, button.y - targetPanel.height - 6);
            }
            status.x = 208; status.y = Math.max(94, nativeStage.stageHeight - 114);
            status.width = Math.max(120, nativeStage.stageWidth - 224);
        }

        private static function keepVisible(event:Event):void {
            if (nativeStage && layer.parent === nativeStage &&
                nativeStage.getChildIndex(layer) != nativeStage.numChildren - 1) {
                nativeStage.setChildIndex(layer, nativeStage.numChildren - 1);
            }
        }

        private static function onClick(event:MouseEvent):void {
            event.stopPropagation();
            if (targetPanel && targetPanel.visible) {
                hideTargets();
                setStatus("Target selection closed. Tap Aim menu to choose again.");
                return;
            }
            if (action != null) {
                try { action(); } catch (error:Error) { report(error); }
            } else setStatus("Game not ready. Last startup step: " + lastCheckpoint);
        }

        public static function setAction(callback:Function):void { action = callback; }

        /**
         * HP is the visible label; the unit ID remains the unique key even
         * when several enemies have the same health.
         */
        public static function showTargets(enemies:Array, weapon:String,
                                           onSelect:Function):void {
            if (!targetPanel) return;
            targetCallback = onSelect;
            while (targetPanel.numChildren) targetPanel.removeChildAt(0);
            var title:TextField = field(18, 0xFFE082);
            title.text = weapon + " | Choose enemy HP";
            title.x = 8; title.y = 6; title.width = 296; title.height = 28;
            targetPanel.addChild(title);
            var i:int = 0;
            for each (var enemy:Object in enemies) {
                if (!enemy.enemy || Number(enemy.hp) <= 0) continue;
                var item:Sprite = new Sprite();
                item.name = String(enemy.id);
                item.buttonMode = true;
                // The label is presentation only. The whole filled row is
                // one large hit target, including taps on its text.
                item.mouseChildren = false;
                item.graphics.beginFill(0x29648B, .98);
                item.graphics.drawRoundRect(4, 34 + i * 42, 284, 38, 8);
                item.graphics.endFill();
                var titleText:TextField = field(18, 0xFFFFFF);
                titleText.text = "HP " + int(enemy.hp) + "  (ID " + enemy.id + ")";
                titleText.x = 13; titleText.y = 39 + i * 42;
                titleText.width = 268; titleText.height = 30;
                item.addChild(titleText);
                // AIR synthesizes CLICK for taps (same path as Aim menu).
                // Do not remove the row on MOUSE_DOWN: that can redirect
                // the subsequent MOUSE_UP/CLICK to the underlying game.
                item.addEventListener(MouseEvent.CLICK, onTargetClick);
                targetPanel.addChild(item);
                i++;
                if (i >= 8) break;
            }
            targetPanel.graphics.clear();
            targetPanel.graphics.beginFill(0x20242A, .96);
            targetPanel.graphics.drawRoundRect(0, 0, 296, 42 + i * 42, 8);
            targetPanel.graphics.endFill();
            targetPanel.visible = true;
            layer.setChildIndex(targetPanel, layer.numChildren - 1);
            layout();
            mark("target menu opened: " + i + " available enemy choices");
        }

        private static function blockTargetPanelInput(event:MouseEvent):void {
            event.stopPropagation();
        }

        private static function onTargetClick(event:MouseEvent):void {
            event.stopImmediatePropagation();
            var selected:String = Sprite(event.currentTarget).name;
            // hideTargets intentionally clears targetCallback. Keep the
            // callback BEFORE hiding, otherwise every selection is dropped.
            var callback:Function = targetCallback;
            hideTargets();
            mark("target selected: ID " + selected);
            if (callback != null) {
                try { callback(selected); } catch (error:Error) { report(error); }
            } else {
                setStatus("Target selection expired. Open Aim menu again.");
            }
        }

        public static function hideTargets():void {
            if (targetPanel) targetPanel.visible = false;
            targetCallback = null;
        }

        public static function setStatus(message:String):void {
            if (status) status.text = message;
        }

        public static function mark(message:String):void {
            lastCheckpoint = message;
            var entry:String = getTimer() + " " + message;
            history.push(entry);
            if (history.length > 40) history.shift();
            trace("FugasAimMod: " + entry);
            if (boot) boot.text = "Fugas v5 | " + history.slice(-3).join("\n");
        }

        private static function onError(event:UncaughtErrorEvent):void {
            report(event.error);
            // Preserve the game's existing error handling; do not suppress it.
        }

        public static function report(error:*):void {
            var message:String = String(error);
            if (error is Error) {
                // Error(error) CONSTRUCTS a new Error on this AIR build,
                // whose stack starts here in report(), hiding the true
                // failing call (e.g. FugasAimMod.render). Keep the
                // original Error object and its captured stack instead.
                try {
                    var original:Error = error as Error;
                    var stack:String = original.getStackTrace();
                    if (stack) message += "\n" + stack;
                } catch (stackError:Error) {
                    // Diagnostics must never throw while reporting another
                    // failure; the original message is still displayed.
                }
            }
            mark("ERROR " + message);
            setStatus(message);
            if (boot) {
                boot.height = 180;
                boot.text = "Fugas v5: " + lastCheckpoint;
                boot.textColor = 0xFF8A80;
            }
            try {
                var saved:SharedObject = SharedObject.getLocal("fugas_diagnostics_v5");
                saved.data.lastError = message;
                saved.data.history = history;
                saved.flush();
            } catch (ignored:Error) {}
        }

        public static function clearPaths():void { if (paths) paths.graphics.clear(); }

        public static function draw(flight:Array, fall:Array, crater:Array):void {
            if (!paths) return;
            paths.graphics.clear();
            polyline(flight, 0x26C6FF, 3);
            polyline(fall, 0x76FF03, 3);
            polyline(crater, 0xFFB74D, 2);
        }

        private static function polyline(points:Array, color:uint, width:Number):void {
            if (!points || points.length == 0) return;
            paths.graphics.lineStyle(width, color, .95);
            paths.graphics.moveTo(points[0][0], points[0][1]);
            for (var i:int = 1; i < points.length; i++) paths.graphics.lineTo(points[i][0], points[i][1]);
        }
    }
}
