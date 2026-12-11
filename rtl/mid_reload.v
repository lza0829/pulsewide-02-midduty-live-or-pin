// 中途改册钩：只裁定“占空参数在本圈何时生效”。
//
// 两套生效时机由编译宏 PW_DUTY_PIN 选择（观测栈按持久化策略文件传宏）：
//   未定义 PW_DUTY_PIN -> mid_live 当圈跟新：
//       load_pulse 当拍即把新占空送入 duty_live，本圈后续拍位直接按新档比较。
//   定义 PW_DUTY_PIN   -> mid_pin 钉到回绕：
//       中途改写先暂存 duty_pending，本圈 duty_live 继续维持旧档；
//       到周期回绕边界（wrap_tick，即计数走到期末、下一拍归 0 的那一边）
//       才提交新档，使下一圈从 count=0 起按新设定执行。
//
// 开场固定好占空的首次装载（pending 尚空）直接落 duty_live，常规走法不变。
// 周期长度改册不在本任务裁定范围内，两条策略下都保持既有即时装载。
module mid_reload (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       load_pulse,
    input  wire [7:0] period_in,
    input  wire [7:0] duty_in,
    input  wire       wrap_tick,
    output reg  [7:0] period_live,
    output reg  [7:0] duty_live
);
`ifdef PW_DUTY_PIN
    reg [7:0] duty_pending;
    reg       duty_armed;  // 有改册正在等回绕提交

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            period_live   <= 8'd16;
            duty_live     <= 8'd6;
            duty_pending  <= 8'd6;
            duty_armed    <= 1'b0;
        end else begin
            // 周期改册分叉本次不裁定：维持即时装载
            if (load_pulse)
                period_live <= period_in;

            if (load_pulse) begin
                // 钉到回绕：无论开场还是圈内改写，新占空先暂存，
                // 本圈 duty_live 一律维持已提交的旧档。
                duty_pending <= duty_in;
                duty_armed   <= 1'b1;
            end else if (wrap_tick && duty_armed) begin
                // 回绕边界提交：新档只从下一圈 count=0 开始生效
                duty_live  <= duty_pending;
                duty_armed <= 1'b0;
            end
        end
    end
`else
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            period_live <= 8'd16;
            duty_live   <= 8'd6;
        end else if (load_pulse) begin
            period_live <= period_in;
            duty_live   <= duty_in;
        end
    end
`endif
endmodule
