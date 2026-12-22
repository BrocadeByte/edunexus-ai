package io.github.brocadebyte.edunexus.trade.service;

import com.baomidou.mybatisplus.extension.service.IService;
import io.github.brocadebyte.edunexus.common.domain.dto.PageDTO;
import io.github.brocadebyte.edunexus.pay.sdk.dto.RefundResultDTO;
import io.github.brocadebyte.edunexus.trade.domain.dto.ApproveFormDTO;
import io.github.brocadebyte.edunexus.trade.domain.dto.RefundCancelDTO;
import io.github.brocadebyte.edunexus.trade.domain.dto.RefundFormDTO;
import io.github.brocadebyte.edunexus.trade.domain.po.RefundApply;
import io.github.brocadebyte.edunexus.trade.domain.query.RefundApplyPageQuery;
import io.github.brocadebyte.edunexus.trade.domain.vo.RefundApplyPageVO;
import io.github.brocadebyte.edunexus.trade.domain.vo.RefundApplyVO;

import java.util.List;

/**
 * <p>
 * 退款申请 服务类
 * </p>
 *
 * @author 虎哥
 * @since 2022-08-29
 */
public interface IRefundApplyService extends IService<RefundApply> {

    List<RefundApply> queryByDetailId(Long id);

    void applyRefund(RefundFormDTO refundFormDTO);

    PageDTO<RefundApplyPageVO> queryRefundApplyByPage(RefundApplyPageQuery pageQuery);

    RefundApplyVO queryRefundDetailById(Long id);

    RefundApplyVO nextRefundApplyToApprove();

    void approveRefundApply(ApproveFormDTO approveDTO);

    void cancelRefundApply(RefundCancelDTO cancelDTO);

    RefundApplyVO queryRefundDetailByDetailId(Long id);

    void handleRefundResult(RefundResultDTO refundResult);

    List<RefundApply> queryApplyToSend(int page, int size);

    void sendRefundRequest(RefundApply refundApply);

    boolean checkRefundStatus(RefundApply refundApply);
}
