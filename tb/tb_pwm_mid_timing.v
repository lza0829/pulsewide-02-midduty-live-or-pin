`timescale 1ns/1ps
// 中途改占空 · 本圈生效时机五档样本台账
//
// 五档（sid 与 harness/mid_timing.py 的 SCENARIOS 一一对应）：
//   1 mid_shorten   中途改矮   P=16 旧档12高 -> 新档5高  基准拍位 rw_slot=1
//   2 mid_lengthen  中途改高   P=16 旧档5高  -> 新档12高 基准拍位 rw_slot=1
//   3 early_rewrite 更早拍位    P=16 旧档12高 -> 新档5高  rw_slot=0
//   4 late_rewrite  紧贴期末   P=16 旧档12高 -> 新档5高  rw_slot=13
//   5 no_change     全程不改册 P=16 固定6高（对照，恒绿）
//
// 拍位约定：rw_slot 是“在第 c 个计数拍的负沿驱动改册脉冲”，该脉冲在
// 结束第 c 拍的那个上升沿被钩采样，新值从第 c+1 拍起进入比较（live），
// 或被暂存到本圈末回绕边界才提交（pin，由编译宏 PW_DUTY_PIN 选择）。
// 每个样本先异步复位、装开场旧档，再对齐到一个干净圈的第 0 拍负沿，
// 逐拍记录 count / duty_live / 比较高电平 raw_high / 对外脚 pwm_p。
module tb_pwm_mid_timing;
    reg clk = 0;
    reg rst_n = 0;
    reg enable = 0;
    reg load_pulse = 0;
    reg [7:0] period_cfg = 8'd16;
    reg [7:0] duty_cfg = 8'd6;
    always #5 clk = ~clk;

    wire pwm_p, pwm_n, wrap_out, sticky, a_seen, b_seen, batch_reject;
    wire [7:0] count_out, rise_count;
    wire [3:0] accepted_id;
    pwm_top dut (
        .clk(clk), .rst_n(rst_n), .enable(enable),
        .load_pulse(load_pulse), .period_cfg(period_cfg), .duty_cfg(duty_cfg),
        .dead_cfg(4'd0),
        .fault_pulse(1'b0), .clear_fault(1'b0),
        .pwm_p(pwm_p), .pwm_n(pwm_n), .count_out(count_out), .wrap_out(wrap_out),
        .rise_count(rise_count), .sticky(sticky), .a_seen(a_seen), .b_seen(b_seen),
        .accepted_id(accepted_id), .batch_reject(batch_reject)
    );

    integer errors;
    integer k;

    // 跑一个样本：采集目标圈（改册所在圈）与下一圈各 16 拍。
    task run_sample;
        input [7:0] sid;
        input [7:0] d0;
        input [7:0] d1;
        input [7:0] rw_slot;
        input       do_change;
        integer c;
        integer guard;
        integer raw_cnt;
        integer pwm_cnt;
        integer rise_target;
        reg prev_pwm;
        begin
            errors = 0;

            // ---- 异步冷复位 + 开场固定占空 ----
            rst_n = 1'b0;
            enable = 1'b0;
            load_pulse = 1'b0;
            duty_cfg = d0;
            period_cfg = 8'd16;
            repeat (2) @(negedge clk);
            rst_n = 1'b1;
            @(posedge clk);
            @(negedge clk);
            enable = 1'b1;
            load_pulse = 1'b1;          // 开场装载旧档 d0
            @(negedge clk);
            load_pulse = 1'b0;

            // ---- 对齐到某个“第 15 拍”负沿，再进下一圈第 0 拍负沿 ----
            guard = 0;
            while (count_out !== 8'd15 && guard < 80) begin
                @(negedge clk);
                guard = guard + 1;
            end
            if (count_out !== 8'd15) begin
                $display("MID_SAMPLE sid=%0d ERROR=align_count15 got=%0d", sid, count_out);
                errors = errors + 1;
            end
            @(negedge clk);  // 目标圈 slot0 的负沿（回绕沿已过）

            // ---- 采集目标圈 16 拍，并在指定拍位驱动中途改册 ----
            raw_cnt = 0;
            pwm_cnt = 0;
            rise_target = 0;
            prev_pwm = pwm_p;
            for (c = 0; c < 16; c = c + 1) begin
                if (count_out !== c[7:0]) begin
                    $display("MID_SLOT sid=%0d ring=target c=%0d ERROR=count_mismatch got=%0d",
                             sid, c, count_out);
                    errors = errors + 1;
                end
                if (dut.raw_high === 1'bx || pwm_p === 1'bx) begin
                    $display("MID_SLOT sid=%0d ring=target c=%0d ERROR=x_value", sid, c);
                    errors = errors + 1;
                end
                if (dut.raw_high) raw_cnt = raw_cnt + 1;
                if (pwm_p) pwm_cnt = pwm_cnt + 1;
                if (c > 0 && pwm_p && !prev_pwm) rise_target = rise_target + 1;
                prev_pwm = pwm_p;
                $display("MID_SLOT sid=%0d ring=target c=%0d count=%0d duty=%0d raw=%b pwm=%b",
                         sid, c, count_out, dut.u_mid.duty_live, dut.raw_high, pwm_p);

                if (do_change && c == rw_slot) begin
                    duty_cfg = d1;
                    load_pulse = 1'b1;
                end else if (load_pulse === 1'b1) begin
                    load_pulse = 1'b0;  // 脉冲只宽一个负沿间隔，下一拍位前撤销
                end
                @(negedge clk);
            end

            // ---- 采集下一圈 16 拍（验证 pin 回绕提交 / live 持续新档）----
            for (c = 0; c < 16; c = c + 1) begin
                if (count_out !== c[7:0]) begin
                    $display("MID_SLOT sid=%0d ring=next c=%0d ERROR=count_mismatch got=%0d",
                             sid, c, count_out);
                    errors = errors + 1;
                end
                $display("MID_SLOT sid=%0d ring=next c=%0d count=%0d duty=%0d raw=%b pwm=%b",
                         sid, c, count_out, dut.u_mid.duty_live, dut.raw_high, pwm_p);
                @(negedge clk);
            end

            // ---- 再跑几拍，让边沿戳记累计，读出 DUT 自身升高计数 ----
            repeat (8) @(posedge clk);
            $display("MID_SAMPLE sid=%0d d0=%0d d1=%0d rw_slot=%0d change=%0d target_raw_high=%0d target_pwm_high=%0d target_rise_in_vec=%0d dut_rise_count=%0d errors=%0d",
                     sid, d0, d1, rw_slot, do_change,
                     raw_cnt, pwm_cnt, rise_target, rise_count, errors);
        end
    endtask

    initial begin
        #1;
`ifdef PW_DUTY_PIN
        $display("MID_MODE_COMPILED mode=mid_pin");
`else
        $display("MID_MODE_COMPILED mode=mid_live");
`endif
        run_sample(8'd1, 8'd12, 8'd5,  8'd1, 1'b1);  // 中途改矮（基准拍位）
        run_sample(8'd2, 8'd5,  8'd12, 8'd1, 1'b1);  // 中途改高（基准拍位）
        run_sample(8'd3, 8'd12, 8'd5,  8'd0, 1'b1);  // 更早拍位改册
        run_sample(8'd4, 8'd12, 8'd5,  8'd13, 1'b1); // 紧贴期末改册
        run_sample(8'd5, 8'd6,  8'd6,  8'd0, 1'b0);  // 全程不改册对照
        repeat (4) @(posedge clk);
        if (errors == 0) begin
            $display("TB_PASS mid timing five samples ledger complete");
        end else begin
            $display("TB_FAIL mid timing ledger errors=%0d", errors);
        end
        $finish;
    end
endmodule
